from __future__ import annotations

import hashlib
import json
import uuid
from io import BytesIO
from pathlib import Path

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile, status
from fastapi.responses import FileResponse
from PIL import Image
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.db.session import get_db
from app.core.storage import UPLOAD_ROOT, safe_child
from app.core.cloudinary_storage import (
    CloudinaryStorageError,
    build_cloudinary_stream_response,
    cloudinary_metadata,
    delete_asset as delete_cloudinary_asset,
    upload_bytes as upload_to_cloudinary,
)
from starlette.concurrency import run_in_threadpool
from app.models import Camera, CameraCalibrationAsset, Zone, ZoneConfigVersion
from app.schemas.cameras import CameraCreate, CameraUpdate, ZoneConfigSnapshotCreate
from app.services.class_catalog import get_class_catalog

router = APIRouter(prefix="/cameras", tags=["cameras and zones"])


def camera_dict(camera: Camera) -> dict:
    return {
        "id": str(camera.id), "camera_key": camera.camera_key, "name": camera.name,
        "location": camera.location, "description": camera.description,
        "frame_width": camera.frame_width, "frame_height": camera.frame_height,
        "fps": camera.fps, "enabled": camera.enabled,
        "stream_endpoint": camera.stream_endpoint, "stream_secret_ref": camera.stream_secret_ref,
        "extra_metadata": camera.extra_metadata, "created_at": camera.created_at,
        "updated_at": camera.updated_at,
    }


def zone_dict(zone: Zone) -> dict:
    return {
        "id": str(zone.id), "camera_id": str(zone.camera_id), "zone_key": zone.zone_key,
        "name": zone.name, "zone_type": zone.zone_type,
        "polygon_normalized": zone.polygon_normalized,
        "monitored_classes": zone.monitored_classes,
        "monitored_global_class_ids": zone.monitored_global_class_ids,
        "enabled": zone.enabled, "current_config_version": zone.current_config_version,
    }


MAX_CALIBRATION_FRAME_BYTES = 16 * 1024 * 1024
ALLOWED_CALIBRATION_TYPES = {"image/jpeg", "image/png", "image/webp"}


def _parse_json_form(raw: str, model, field_name: str):
    try:
        return model.model_validate_json(raw)
    except Exception as exc:
        raise HTTPException(status_code=422, detail=f"Invalid {field_name}: {exc}") from exc



def _apply_zone_snapshot(db: Session, camera: Camera, payload: ZoneConfigSnapshotCreate) -> ZoneConfigVersion:
    """Create a new immutable snapshot and update current zone rows atomically."""
    if len({zone.zone_id for zone in payload.zones}) != len(payload.zones):
        raise HTTPException(status_code=422, detail="Zone IDs must be unique within a camera configuration.")

    latest_version = db.scalar(select(func.max(ZoneConfigVersion.config_version)).where(
        ZoneConfigVersion.camera_id == camera.id
    ))
    next_version = int(latest_version or 0) + 1
    class_catalog = get_class_catalog()
    valid_ids = {int(item["global_class_id"]) for item in class_catalog}

    normalized_zones = []
    for zone_data in payload.zones:
        zone = zone_data.model_dump()
        classes = zone.get("monitored_classes") or class_catalog
        class_ids = zone.get("monitored_global_class_ids") or [
            int(item["global_class_id"]) for item in classes
        ]
        class_ids = sorted(set(int(value) for value in class_ids))
        if not class_ids or any(value not in valid_ids for value in class_ids):
            raise HTTPException(status_code=422, detail=f"Zone {zone_data.zone_id} has invalid or empty monitored class IDs.")
        classes_by_id = {int(item["global_class_id"]): item for item in class_catalog}
        canonical_classes = []
        for class_id in class_ids:
            canonical = classes_by_id[class_id]
            supplied = next((item for item in classes if int(item.get("global_class_id", -1)) == class_id), None)
            if supplied and supplied.get("source_model") != canonical["source_model"]:
                raise HTTPException(status_code=422, detail=f"Invalid model source for global class {class_id}.")
            canonical_classes.append({
                key: canonical[key] for key in (
                    "global_class_id", "model_class_id", "source_model", "class_name", "selection_key"
                )
            })
        zone["monitored_classes"] = canonical_classes
        zone["monitored_global_class_ids"] = class_ids
        normalized_zones.append(zone)

    config_payload = {
        "camera_id": camera.camera_key,
        "config_version": next_version,
        "schema_version": int(payload.schema_version),
        "class_catalog_version": int(payload.class_catalog_version),
        "coordinate_space": "normalized_0_1",
        "zones": normalized_zones,
    }
    version_row = ZoneConfigVersion(
        camera_id=camera.id, config_version=next_version,
        schema_version=payload.schema_version,
        class_catalog_version=payload.class_catalog_version,
        coordinate_space="normalized_0_1", config_payload=config_payload,
        created_by=payload.created_by,
    )
    db.add(version_row)
    db.flush()

    incoming_keys = set()
    for zone_data in normalized_zones:
        zone_key = zone_data["zone_id"]
        incoming_keys.add(zone_key)
        zone_row = db.scalar(select(Zone).where(Zone.camera_id == camera.id, Zone.zone_key == zone_key))
        values = {
            "name": zone_data["name"], "zone_type": zone_data["zone_type"],
            "polygon_normalized": zone_data["polygon_normalized"],
            "monitored_classes": zone_data["monitored_classes"],
            "monitored_global_class_ids": zone_data["monitored_global_class_ids"],
            "enabled": bool(zone_data.get("enabled", True)),
            "current_config_version": next_version,
        }
        if zone_row is None:
            db.add(Zone(camera_id=camera.id, zone_key=zone_key, **values))
        else:
            for key, value in values.items():
                setattr(zone_row, key, value)

    for zone_row in db.scalars(select(Zone).where(Zone.camera_id == camera.id)).all():
        if zone_row.zone_key not in incoming_keys:
            zone_row.enabled = False
            zone_row.current_config_version = next_version

    return version_row


async def _store_calibration_frame(
    db: Session, camera: Camera, uploaded: UploadFile, *, frame_index: int | None, frame_time_ms: int | None,
) -> CameraCalibrationAsset:
    if uploaded.content_type not in ALLOWED_CALIBRATION_TYPES:
        raise HTTPException(status_code=415, detail="Calibration frame must be JPEG, PNG or WebP.")
    data = await uploaded.read(MAX_CALIBRATION_FRAME_BYTES + 1)
    if not data:
        raise HTTPException(status_code=400, detail="Calibration frame is empty.")
    if len(data) > MAX_CALIBRATION_FRAME_BYTES:
        raise HTTPException(status_code=413, detail="Calibration frame exceeds 16 MB.")
    valid_magic = (
        (uploaded.content_type == "image/jpeg" and data.startswith(b"\xff\xd8\xff"))
        or (uploaded.content_type == "image/png" and data.startswith(b"\x89PNG\r\n\x1a\n"))
        or (uploaded.content_type == "image/webp" and len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP")
    )
    if not valid_magic:
        raise HTTPException(status_code=415, detail="Calibration frame content does not match its image type.")
    if not camera.frame_width or not camera.frame_height:
        raise HTTPException(status_code=422, detail="Camera calibration width and height are required.")
    if frame_index is not None and frame_index < 0:
        raise HTTPException(status_code=422, detail="Calibration frame index cannot be negative.")
    if frame_time_ms is not None and frame_time_ms < 0:
        raise HTTPException(status_code=422, detail="Calibration frame time cannot be negative.")
    try:
        with Image.open(BytesIO(data)) as image:
            image.verify()
        with Image.open(BytesIO(data)) as image:
            actual_size = image.size
    except Exception as exc:
        raise HTTPException(status_code=415, detail="Calibration frame is not a valid decodable image.") from exc
    if actual_size != (camera.frame_width, camera.frame_height):
        raise HTTPException(
            status_code=422,
            detail=(f"Calibration image dimensions {actual_size[0]}x{actual_size[1]} do not match "
                    f"camera metadata {camera.frame_width}x{camera.frame_height}."),
        )

    latest_version = db.scalar(select(func.max(CameraCalibrationAsset.calibration_version)).where(
        CameraCalibrationAsset.camera_id == camera.id
    ))
    version = int(latest_version or 0) + 1
    suffix = {"image/jpeg": ".jpg", "image/png": ".png", "image/webp": ".webp"}[uploaded.content_type]
    original_filename = Path(uploaded.filename or f"calibration-frame{suffix}").name[:255]
    public_id = (
        f"border-surveillance/camera-calibrations/{camera.camera_key}/"
        f"calibration_v{version}_{uuid.uuid4().hex}"
    )
    try:
        uploaded_asset = await run_in_threadpool(
            upload_to_cloudinary,
            data,
            public_id=public_id,
            resource_type="image",
            filename=original_filename,
        )
    except CloudinaryStorageError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc

    row = CameraCalibrationAsset(
        camera_id=camera.id, calibration_version=version, storage_provider="cloudinary",
        storage_key=uploaded_asset["public_id"], original_filename=original_filename,
        content_type=uploaded.content_type, size_bytes=len(data),
        sha256=hashlib.sha256(data).hexdigest(), frame_width=camera.frame_width,
        frame_height=camera.frame_height, fps=camera.fps, frame_index=frame_index,
        frame_time_ms=frame_time_ms,
        metadata_json={
            "source": "frontend_camera_zone_editor",
            "cloudinary": cloudinary_metadata(uploaded_asset, resource_type="image"),
        },
    )
    db.add(row)
    return row


def _delete_calibration_asset(row: CameraCalibrationAsset) -> None:
    """Best-effort cleanup if the surrounding DB transaction is rolled back."""
    if row.storage_provider == "cloudinary" and row.storage_key:
        details = (row.metadata_json or {}).get("cloudinary") or {}
        resource_type = details.get("resource_type", "image")
        delete_cloudinary_asset(row.storage_key, resource_type=resource_type)


def _calibration_dict(row: CameraCalibrationAsset) -> dict:
    return {
        "id": str(row.id), "calibration_version": row.calibration_version,
        "frame_width": row.frame_width, "frame_height": row.frame_height, "fps": row.fps,
        "frame_index": row.frame_index, "frame_time_ms": row.frame_time_ms,
        "original_filename": row.original_filename, "content_type": row.content_type,
        "size_bytes": row.size_bytes, "sha256": row.sha256,
        "created_at": row.created_at,
        "frame_url": f"/api/v1/cameras/calibration-assets/{row.id}/frame",
    }


@router.post("", status_code=status.HTTP_201_CREATED)
def create_camera(payload: CameraCreate, db: Session = Depends(get_db)):
    if db.scalar(select(Camera.id).where(Camera.camera_key == payload.camera_key)):
        raise HTTPException(status_code=409, detail="Camera key already exists.")
    camera = Camera(**payload.model_dump())
    db.add(camera)
    db.commit()
    db.refresh(camera)
    return camera_dict(camera)


@router.get("")
def list_cameras(
    enabled: bool | None = None,
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
):
    query = select(Camera)
    count_query = select(func.count()).select_from(Camera)
    if enabled is not None:
        query = query.where(Camera.enabled.is_(enabled))
        count_query = count_query.where(Camera.enabled.is_(enabled))
    total = db.scalar(count_query) or 0
    items = db.scalars(query.order_by(Camera.camera_key).limit(limit).offset(offset)).all()
    return {"items": [camera_dict(item) for item in items], "limit": limit, "offset": offset, "total": total}


@router.get("/class-catalog")
def read_class_catalog():
    items = get_class_catalog()
    return {"catalog_version": 1, "total_classes": len(items), "items": items}


@router.get("/{camera_key}")
def get_camera(camera_key: str, db: Session = Depends(get_db)):
    camera = db.scalar(select(Camera).where(Camera.camera_key == camera_key))
    if not camera:
        raise HTTPException(status_code=404, detail="Camera not found.")
    return camera_dict(camera)


@router.patch("/{camera_key}")
def update_camera(camera_key: str, payload: CameraUpdate, db: Session = Depends(get_db)):
    camera = db.scalar(select(Camera).where(Camera.camera_key == camera_key))
    if not camera:
        raise HTTPException(status_code=404, detail="Camera not found.")
    changes = payload.model_dump(exclude_unset=True)
    non_nullable_fields = {"name", "location", "description", "enabled", "extra_metadata"}
    for key, value in changes.items():
        if key in non_nullable_fields and value is None:
            raise HTTPException(status_code=422, detail=f"{key} cannot be null.")
        if key == "stream_endpoint" and value and "@" in value.split("://", 1)[-1].split("/", 1)[0]:
            raise HTTPException(status_code=422, detail="Do not store stream credentials in stream_endpoint; use stream_secret_ref.")
        setattr(camera, key, value)
    db.commit()
    db.refresh(camera)
    return camera_dict(camera)


@router.post("/onboard", status_code=status.HTTP_201_CREATED)
async def onboard_camera(
    camera_json: str = Form(...),
    zone_config_json: str = Form(...),
    calibration_frame: UploadFile = File(...),
    calibration_frame_index: int | None = Form(default=None),
    calibration_time_ms: int | None = Form(default=None),
    db: Session = Depends(get_db),
):
    """Create a camera, calibration frame and initial zone snapshot atomically."""
    camera_payload = _parse_json_form(camera_json, CameraCreate, "camera metadata")
    zone_payload = _parse_json_form(zone_config_json, ZoneConfigSnapshotCreate, "zone configuration")
    if db.scalar(select(Camera.id).where(Camera.camera_key == camera_payload.camera_key)):
        raise HTTPException(status_code=409, detail="Camera key already exists.")
    if not camera_payload.frame_width or not camera_payload.frame_height:
        raise HTTPException(status_code=422, detail="Select a calibration frame before saving the camera.")

    stored_calibration: CameraCalibrationAsset | None = None
    committed = False
    try:
        camera = Camera(**camera_payload.model_dump())
        db.add(camera)
        db.flush()
        version_row = _apply_zone_snapshot(db, camera, zone_payload)
        calibration = await _store_calibration_frame(
            db, camera, calibration_frame, frame_index=calibration_frame_index,
            frame_time_ms=calibration_time_ms,
        )
        stored_calibration = calibration
        db.commit()
        committed = True
        db.refresh(camera)
        db.refresh(version_row)
        db.refresh(calibration)
        return {
            "camera": camera_dict(camera),
            "zone_config_version": version_row.config_version,
            "zone_count": len(zone_payload.zones),
            "calibration": _calibration_dict(calibration),
        }
    except HTTPException:
        db.rollback()
        if stored_calibration and not committed:
            _delete_calibration_asset(stored_calibration)
        raise
    except IntegrityError as exc:
        db.rollback()
        if stored_calibration and not committed:
            _delete_calibration_asset(stored_calibration)
        raise HTTPException(
            status_code=409,
            detail="Camera registration conflicted with an existing camera key or configuration version.",
        ) from exc
    except Exception:
        db.rollback()
        if stored_calibration and not committed:
            _delete_calibration_asset(stored_calibration)
        raise
    finally:
        await calibration_frame.close()


@router.put("/{camera_key}/configuration")
async def update_camera_configuration(
    camera_key: str,
    camera_json: str = Form(...),
    zone_config_json: str = Form(...),
    calibration_frame: UploadFile | None = File(default=None),
    calibration_frame_index: int | None = Form(default=None),
    calibration_time_ms: int | None = Form(default=None),
    db: Session = Depends(get_db),
):
    """Update camera metadata and create a new immutable zone snapshot."""
    camera_payload = _parse_json_form(camera_json, CameraCreate, "camera metadata")
    zone_payload = _parse_json_form(zone_config_json, ZoneConfigSnapshotCreate, "zone configuration")
    if camera_payload.camera_key != camera_key:
        raise HTTPException(status_code=422, detail="camera_key in camera_json must match the URL.")
    camera = db.scalar(select(Camera).where(Camera.camera_key == camera_key).with_for_update())
    if camera is None:
        raise HTTPException(status_code=404, detail="Camera not found.")

    stored_calibration: CameraCalibrationAsset | None = None
    committed = False
    try:
        changes = camera_payload.model_dump(exclude={"camera_key"})
        if calibration_frame is None:
            current_calibration = db.scalar(select(CameraCalibrationAsset).where(
                CameraCalibrationAsset.camera_id == camera.id
            ).order_by(CameraCalibrationAsset.calibration_version.desc()).limit(1))
            if current_calibration is None:
                raise HTTPException(
                    status_code=422,
                    detail="This camera has no saved calibration frame. Upload a representative video, capture a frame, and save it with the configuration.",
                )
            if (
                camera_payload.frame_width != current_calibration.frame_width
                or camera_payload.frame_height != current_calibration.frame_height
            ):
                raise HTTPException(
                    status_code=422,
                    detail="Changing calibration dimensions requires uploading and capturing a new calibration frame.",
                )
        for key, value in changes.items():
            setattr(camera, key, value)
        version_row = _apply_zone_snapshot(db, camera, zone_payload)
        calibration = None
        if calibration_frame is not None:
            calibration = await _store_calibration_frame(
                db, camera, calibration_frame, frame_index=calibration_frame_index,
                frame_time_ms=calibration_time_ms,
            )
            stored_calibration = calibration
        db.commit()
        committed = True
        db.refresh(camera)
        db.refresh(version_row)
        if calibration:
            db.refresh(calibration)
        else:
            calibration = db.scalar(select(CameraCalibrationAsset).where(
                CameraCalibrationAsset.camera_id == camera.id
            ).order_by(CameraCalibrationAsset.calibration_version.desc()).limit(1))
        return {
            "camera": camera_dict(camera),
            "zone_config_version": version_row.config_version,
            "zone_count": len(zone_payload.zones),
            "calibration": _calibration_dict(calibration) if calibration else None,
        }
    except HTTPException:
        db.rollback()
        if stored_calibration and not committed:
            _delete_calibration_asset(stored_calibration)
        raise
    except IntegrityError as exc:
        db.rollback()
        if stored_calibration and not committed:
            _delete_calibration_asset(stored_calibration)
        raise HTTPException(
            status_code=409,
            detail="The camera configuration conflicted with an existing version.",
        ) from exc
    except Exception:
        db.rollback()
        if stored_calibration and not committed:
            _delete_calibration_asset(stored_calibration)
        raise
    finally:
        if calibration_frame is not None:
            await calibration_frame.close()


@router.get("/{camera_key}/calibration")
def get_camera_calibration(camera_key: str, db: Session = Depends(get_db)):
    camera = db.scalar(select(Camera).where(Camera.camera_key == camera_key))
    if camera is None:
        raise HTTPException(status_code=404, detail="Camera not found.")
    row = db.scalar(select(CameraCalibrationAsset).where(
        CameraCalibrationAsset.camera_id == camera.id
    ).order_by(CameraCalibrationAsset.calibration_version.desc()).limit(1))
    if row is None:
        raise HTTPException(status_code=404, detail="Camera has no calibration frame.")
    return _calibration_dict(row)


@router.get("/calibration-assets/{asset_id}/frame")
def get_calibration_frame(asset_id: uuid.UUID, db: Session = Depends(get_db)):
    row = db.get(CameraCalibrationAsset, asset_id)
    if row is None:
        raise HTTPException(status_code=404, detail="Calibration frame not found.")
    if row.storage_provider == "cloudinary":
        try:
            return build_cloudinary_stream_response(
                storage_key=row.storage_key,
                metadata_json=row.metadata_json or {},
                content_type=row.content_type,
                filename=row.original_filename,
            )
        except CloudinaryStorageError as exc:
            raise HTTPException(status_code=502, detail="Could not retrieve the calibration image.") from exc
    # Backwards compatibility for any pre-Cloudinary local assets.
    try:
        path = safe_child(UPLOAD_ROOT, row.storage_key)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="Invalid calibration storage key.") from exc
    if not path.is_file():
        raise HTTPException(status_code=404, detail="Calibration image file is missing from storage.")
    return FileResponse(path, media_type=row.content_type, filename=row.original_filename)


@router.get("/{camera_key}/zones")
def list_zones(camera_key: str, db: Session = Depends(get_db)):
    camera = db.scalar(select(Camera).where(Camera.camera_key == camera_key))
    if not camera:
        raise HTTPException(status_code=404, detail="Camera not found.")
    zones = db.scalars(select(Zone).where(Zone.camera_id == camera.id).order_by(Zone.zone_key)).all()
    return {"camera_key": camera_key, "items": [zone_dict(zone) for zone in zones]}


@router.post("/{camera_key}/zone-config-versions", status_code=status.HTTP_201_CREATED)
def save_zone_config_snapshot(
    camera_key: str,
    payload: ZoneConfigSnapshotCreate,
    db: Session = Depends(get_db),
):
    """Persist one complete ZoneManager-style snapshot and synchronize current zones.

    The config version is immutable. Re-sending the same version and payload is
    idempotent; reusing a version number with different content is rejected.
    """
    camera = db.scalar(select(Camera).where(Camera.camera_key == camera_key))
    if not camera:
        raise HTTPException(status_code=404, detail="Camera not found.")

    config_payload = {
        "camera_id": camera_key,
        "config_version": payload.config_version,
        "schema_version": payload.schema_version,
        "class_catalog_version": payload.class_catalog_version,
        "coordinate_space": payload.coordinate_space,
        "zones": [zone.model_dump() for zone in payload.zones],
    }
    existing_version = db.scalar(select(ZoneConfigVersion).where(
        ZoneConfigVersion.camera_id == camera.id,
        ZoneConfigVersion.config_version == payload.config_version,
    ))
    if existing_version:
        if existing_version.config_payload != config_payload:
            raise HTTPException(status_code=409, detail="This config_version already exists with different content.")
        return {"id": str(existing_version.id), "camera_key": camera_key,
                "config_version": existing_version.config_version, "created": False}

    version_row = ZoneConfigVersion(
        camera_id=camera.id,
        config_version=payload.config_version,
        schema_version=payload.schema_version,
        class_catalog_version=payload.class_catalog_version,
        coordinate_space=payload.coordinate_space,
        config_payload=config_payload,
        created_by=payload.created_by,
    )
    db.add(version_row)

    incoming_keys = set()
    for zone_data in payload.zones:
        incoming_keys.add(zone_data.zone_id)
        zone = db.scalar(select(Zone).where(
            Zone.camera_id == camera.id,
            Zone.zone_key == zone_data.zone_id,
        ))
        values = {
            "name": zone_data.name,
            "zone_type": zone_data.zone_type,
            "polygon_normalized": zone_data.polygon_normalized,
            "monitored_classes": zone_data.monitored_classes,
            "monitored_global_class_ids": zone_data.monitored_global_class_ids,
            "enabled": zone_data.enabled,
            "current_config_version": payload.config_version,
        }
        if zone is None:
            zone = Zone(camera_id=camera.id, zone_key=zone_data.zone_id, **values)
            db.add(zone)
        else:
            for key, value in values.items():
                setattr(zone, key, value)

    # Zones removed from a new complete snapshot are retained for history but disabled.
    current_zones = db.scalars(select(Zone).where(Zone.camera_id == camera.id)).all()
    for zone in current_zones:
        if zone.zone_key not in incoming_keys:
            zone.enabled = False
            zone.current_config_version = payload.config_version

    db.commit()
    db.refresh(version_row)
    return {"id": str(version_row.id), "camera_key": camera_key,
            "config_version": payload.config_version, "zone_count": len(payload.zones), "created": True}


@router.get("/{camera_key}/zone-config-versions")
def list_zone_config_versions(camera_key: str, db: Session = Depends(get_db)):
    camera = db.scalar(select(Camera).where(Camera.camera_key == camera_key))
    if not camera:
        raise HTTPException(status_code=404, detail="Camera not found.")
    versions = db.scalars(select(ZoneConfigVersion).where(
        ZoneConfigVersion.camera_id == camera.id
    ).order_by(ZoneConfigVersion.config_version.desc())).all()
    return [{"id": str(row.id), "config_version": row.config_version,
             "schema_version": row.schema_version,
             "class_catalog_version": row.class_catalog_version,
             "coordinate_space": row.coordinate_space,
             "created_at": row.created_at, "created_by": row.created_by}
            for row in versions]
