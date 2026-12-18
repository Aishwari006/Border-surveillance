from __future__ import annotations

from datetime import datetime, timezone
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db.session import get_db
from app.models import (
    AnalysisRun, AnomalyAssessment, Camera, Detection, MediaAsset, Track,
    TrackObservation, ZoneConfigVersion, ZoneOccupancySnapshot,
)
from app.schemas.analyses import AnalysisRunCreate, AnalysisRunStatusUpdate, AnomalyAssessmentCreate
from app.schemas.media import MediaAssetCreate
from app.schemas.progress import AnalysisRunMetadataUpdate

router = APIRouter(prefix="/analysis-runs", tags=["analysis runs and media"])


def analysis_dict(row: AnalysisRun) -> dict:
    return {
        "id": str(row.id), "client_run_key": str(row.client_run_key) if row.client_run_key else None,
        "camera_id": str(row.camera_id),
        "zone_config_version_id": str(row.zone_config_version_id) if row.zone_config_version_id else None,
        "camera_calibration_asset_id": str(row.camera_calibration_asset_id) if row.camera_calibration_asset_id else None,
        "status": row.status, "trigger_type": row.trigger_type,
        "source_video_uri": row.source_video_uri,
        "source_video_filename": row.source_video_filename,
        "source_video_sha256": row.source_video_sha256,
        "source_video_size_bytes": row.source_video_size_bytes,
        "fps": row.fps, "frame_width": row.frame_width, "frame_height": row.frame_height,
        "total_frames": row.total_frames, "duration_ms": row.duration_ms,
        "capture_started_at_utc": row.capture_started_at_utc,
        "processing_started_at": row.processing_started_at,
        "processing_completed_at": row.processing_completed_at,
        "processing_duration_ms": row.processing_duration_ms,
        "pipeline_version": row.pipeline_version,
        "run_config": row.run_config, "model_manifest": row.model_manifest,
        "summary": row.summary, "error_code": row.error_code,
        "error_message": row.error_message, "worker_id": row.worker_id,
        "worker_heartbeat_at": row.worker_heartbeat_at, "created_at": row.created_at,
        "updated_at": row.updated_at,
    }


@router.post("", status_code=status.HTTP_201_CREATED)
def create_analysis_run(payload: AnalysisRunCreate, response: Response, db: Session = Depends(get_db)):
    if payload.client_run_key is not None:
        existing_run = db.scalar(select(AnalysisRun).where(AnalysisRun.client_run_key == payload.client_run_key))
        if existing_run is not None:
            response.status_code = status.HTTP_200_OK
            return analysis_dict(existing_run)

    camera = db.scalar(select(Camera).where(Camera.camera_key == payload.camera_key))
    if not camera:
        raise HTTPException(status_code=404, detail="Camera is not registered in PostgreSQL. Create/sync the camera first.")
    zone_version_id = None
    if payload.zone_config_version is not None:
        version = db.scalar(select(ZoneConfigVersion).where(
            ZoneConfigVersion.camera_id == camera.id,
            ZoneConfigVersion.config_version == payload.zone_config_version,
        ))
        if not version:
            raise HTTPException(status_code=404, detail="The requested zone configuration version is not stored for this camera.")
        zone_version_id = version.id

    now = datetime.now(timezone.utc)
    values = payload.model_dump(exclude={"camera_key", "zone_config_version"})
    row = AnalysisRun(
        camera_id=camera.id,
        zone_config_version_id=zone_version_id,
        status="running",
        processing_started_at=now,
        **values,
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    return analysis_dict(row)


@router.get("")
def list_analysis_runs(
    camera_key: str | None = None,
    run_status: str | None = Query(default=None, alias="status"),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
):
    query = select(AnalysisRun).join(Camera, AnalysisRun.camera_id == Camera.id)
    count_query = select(func.count()).select_from(AnalysisRun).join(Camera, AnalysisRun.camera_id == Camera.id)
    if camera_key:
        query = query.where(Camera.camera_key == camera_key)
        count_query = count_query.where(Camera.camera_key == camera_key)
    if run_status:
        query = query.where(AnalysisRun.status == run_status)
        count_query = count_query.where(AnalysisRun.status == run_status)
    total = db.scalar(count_query) or 0
    rows = db.scalars(query.order_by(AnalysisRun.created_at.desc()).limit(limit).offset(offset)).all()
    return {"items": [analysis_dict(row) for row in rows], "limit": limit, "offset": offset, "total": total}


@router.get("/{run_id}")
def get_analysis_run(run_id: UUID, db: Session = Depends(get_db)):
    row = db.get(AnalysisRun, run_id)
    if not row:
        raise HTTPException(status_code=404, detail="Analysis run not found.")
    return analysis_dict(row)


@router.patch("/{run_id}/status")
def update_analysis_status(run_id: UUID, payload: AnalysisRunStatusUpdate, db: Session = Depends(get_db)):
    row = db.get(AnalysisRun, run_id)
    if not row:
        raise HTTPException(status_code=404, detail="Analysis run not found.")
    allowed_transitions = {
        "queued": {"running", "cancelled", "failed"},
        "running": {"completed", "failed", "cancelled"},
        "completed": set(),
        "failed": set(),
        "cancelled": set(),
    }
    if payload.status != row.status and payload.status not in allowed_transitions[row.status]:
        raise HTTPException(
            status_code=409,
            detail=f"Invalid analysis-run status transition: {row.status} -> {payload.status}.",
        )
    now = datetime.now(timezone.utc)
    row.status = payload.status
    if payload.summary is not None:
        row.summary = payload.summary
    row.error_code = payload.error_code
    row.error_message = payload.error_message
    if payload.status in {"completed", "failed", "cancelled"}:
        row.processing_completed_at = now
        if row.processing_started_at:
            started_at = row.processing_started_at
            # SQLite-based route tests may return naive datetimes for
            # DateTime(timezone=True); PostgreSQL returns timezone-aware values.
            if started_at.tzinfo is None:
                started_at = started_at.replace(tzinfo=timezone.utc)
            row.processing_duration_ms = max(0, int((now - started_at).total_seconds() * 1000))
    elif payload.status == "running" and row.processing_started_at is None:
        row.processing_started_at = now
    db.commit()
    db.refresh(row)
    return analysis_dict(row)


@router.patch("/{run_id}/metadata")
def update_analysis_metadata(run_id: UUID, payload: AnalysisRunMetadataUpdate, db: Session = Depends(get_db)):
    row = db.get(AnalysisRun, run_id)
    if row is None:
        raise HTTPException(status_code=404, detail="Analysis run not found.")
    if row.status not in {"queued", "running"}:
        raise HTTPException(status_code=409, detail="Cannot change processing metadata after a run is terminal.")
    for key, value in payload.model_dump(exclude_unset=True).items():
        setattr(row, key, value)
    db.commit()
    db.refresh(row)
    return analysis_dict(row)


@router.post("/{run_id}/anomaly-assessment", status_code=status.HTTP_201_CREATED)
def save_anomaly_assessment(run_id: UUID, payload: AnomalyAssessmentCreate, db: Session = Depends(get_db)):
    run = db.get(AnalysisRun, run_id)
    if not run:
        raise HTTPException(status_code=404, detail="Analysis run not found.")
    requested = payload.model_dump()
    existing = db.scalar(select(AnomalyAssessment).where(AnomalyAssessment.analysis_run_id == run_id))
    if existing:
        existing_payload = {
            "pipeline_name": existing.pipeline_name,
            "binary_prediction": existing.binary_prediction,
            "normal_score": existing.normal_score,
            "suspicious_score": existing.suspicious_score,
            "binary_threshold": existing.binary_threshold,
            "sampled_frames": existing.sampled_frames,
            "source_total_frames": existing.source_total_frames,
            "source_fps": existing.source_fps,
            "feature_shape": existing.feature_shape,
            "stage2_status": existing.stage2_status,
            "stage2_predicted_category": existing.stage2_predicted_category,
            "stage2_confidence": existing.stage2_confidence,
            "stage2_probabilities": existing.stage2_probabilities,
            "stage1_result": existing.stage1_result,
            "stage2_result": existing.stage2_result,
        }
        if existing_payload != requested:
            raise HTTPException(
                status_code=409,
                detail="A different anomaly assessment already exists for this analysis run.",
            )
        response.status_code = status.HTTP_200_OK
        return {"id": str(existing.id), "analysis_run_id": str(existing.analysis_run_id),
                **existing_payload, "created_at": existing.created_at, "created": False}
    row = AnomalyAssessment(analysis_run_id=run_id, **requested)
    db.add(row)
    db.commit()
    db.refresh(row)
    return {"id": str(row.id), "analysis_run_id": str(row.analysis_run_id),
            **requested, "created_at": row.created_at, "created": True}


@router.get("/{run_id}/anomaly-assessment")
def get_anomaly_assessment(run_id: UUID, db: Session = Depends(get_db)):
    row = db.scalar(select(AnomalyAssessment).where(AnomalyAssessment.analysis_run_id == run_id))
    if not row:
        raise HTTPException(status_code=404, detail="Anomaly assessment not found.")
    return {"id": str(row.id), "analysis_run_id": str(row.analysis_run_id),
            "pipeline_name": row.pipeline_name, "binary_prediction": row.binary_prediction,
            "normal_score": row.normal_score, "suspicious_score": row.suspicious_score,
            "binary_threshold": row.binary_threshold, "sampled_frames": row.sampled_frames,
            "source_total_frames": row.source_total_frames, "source_fps": row.source_fps,
            "feature_shape": row.feature_shape, "stage2_status": row.stage2_status,
            "stage2_predicted_category": row.stage2_predicted_category,
            "stage2_confidence": row.stage2_confidence,
            "stage2_probabilities": row.stage2_probabilities,
            "stage1_result": row.stage1_result, "stage2_result": row.stage2_result,
            "created_at": row.created_at}


@router.post("/{run_id}/media-assets", status_code=status.HTTP_201_CREATED)
def register_media_asset(run_id: UUID, payload: MediaAssetCreate, db: Session = Depends(get_db)):
    run = db.get(AnalysisRun, run_id)
    if not run:
        raise HTTPException(status_code=404, detail="Analysis run not found.")
    existing = db.scalar(select(MediaAsset).where(
        MediaAsset.analysis_run_id == run.id,
        MediaAsset.asset_type == payload.asset_type,
        MediaAsset.storage_key == payload.storage_key,
    ))
    if existing is not None:
        return {"id": str(existing.id), "analysis_run_id": str(run.id),
                "asset_type": existing.asset_type,
                "storage_provider": existing.storage_provider,
                "storage_key": existing.storage_key,
                "original_filename": existing.original_filename,
                "content_type": existing.content_type,
                "size_bytes": existing.size_bytes, "sha256": existing.sha256,
                "frame_index": existing.frame_index,
                "video_timestamp_ms": existing.video_timestamp_ms,
                "width": existing.width, "height": existing.height,
                "metadata_json": existing.metadata_json, "created": False,
                "created_at": existing.created_at}
    row = MediaAsset(
        analysis_run_id=run.id,
        camera_id=run.camera_id,
        **payload.model_dump(),
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    return {"id": str(row.id), "analysis_run_id": str(run.id), "asset_type": row.asset_type,
            "storage_provider": row.storage_provider, "storage_key": row.storage_key,
            "original_filename": row.original_filename, "content_type": row.content_type,
            "size_bytes": row.size_bytes, "sha256": row.sha256,
            "frame_index": row.frame_index, "video_timestamp_ms": row.video_timestamp_ms,
            "width": row.width, "height": row.height, "metadata_json": row.metadata_json,
            "created_at": row.created_at}


@router.get("/{run_id}/media-assets")
def list_run_media_assets(run_id: UUID, db: Session = Depends(get_db)):
    if not db.get(AnalysisRun, run_id):
        raise HTTPException(status_code=404, detail="Analysis run not found.")
    rows = db.scalars(select(MediaAsset).where(MediaAsset.analysis_run_id == run_id).order_by(MediaAsset.created_at)).all()
    return {"analysis_run_id": str(run_id), "items": [
        {"id": str(row.id), "asset_type": row.asset_type, "storage_provider": row.storage_provider,
         "storage_key": row.storage_key, "original_filename": row.original_filename,
         "content_type": row.content_type, "size_bytes": row.size_bytes, "sha256": row.sha256,
         "frame_index": row.frame_index, "video_timestamp_ms": row.video_timestamp_ms,
         "width": row.width, "height": row.height, "metadata_json": row.metadata_json,
         "created_at": row.created_at}
        for row in rows
    ]}


@router.get("/{run_id}/detections")
def list_run_detections(
    run_id: UUID,
    frame_index: int | None = Query(default=None, ge=0),
    global_class_id: int | None = Query(default=None, ge=0),
    class_name: str | None = None,
    limit: int = Query(default=200, ge=1, le=2000),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
):
    if not db.get(AnalysisRun, run_id):
        raise HTTPException(status_code=404, detail="Analysis run not found.")
    query = select(Detection).where(Detection.analysis_run_id == run_id)
    count_query = select(func.count()).select_from(Detection).where(Detection.analysis_run_id == run_id)
    if frame_index is not None:
        query = query.where(Detection.frame_index == frame_index)
        count_query = count_query.where(Detection.frame_index == frame_index)
    if global_class_id is not None:
        query = query.where(Detection.global_class_id == global_class_id)
        count_query = count_query.where(Detection.global_class_id == global_class_id)
    if class_name:
        query = query.where(Detection.class_name == class_name)
        count_query = count_query.where(Detection.class_name == class_name)
    total = db.scalar(count_query) or 0
    rows = db.scalars(query.order_by(Detection.frame_index, Detection.id).limit(limit).offset(offset)).all()
    return {
        "items": [
            {"id": row.id, "analysis_run_id": str(row.analysis_run_id),
             "track_id": str(row.track_id) if row.track_id else None,
             "associated_vehicle_track_id": str(row.associated_vehicle_track_id) if row.associated_vehicle_track_id else None,
             "frame_index": row.frame_index, "video_timestamp_ms": row.video_timestamp_ms,
             "class_name": row.class_name, "global_class_id": row.global_class_id,
             "model_class_id": row.model_class_id, "source_model": row.source_model,
             "confidence": row.confidence, "bbox_xyxy": [row.x1, row.y1, row.x2, row.y2],
             "point_xy": [row.point_x, row.point_y] if row.point_x is not None and row.point_y is not None else None,
             "source_track_id": row.source_track_id, "registration_number": row.registration_number,
             "ocr_confidence": row.ocr_confidence, "raw_payload": row.raw_payload}
            for row in rows
        ],
        "limit": limit, "offset": offset, "total": total,
    }


@router.get("/{run_id}/tracks")
def list_run_tracks(
    run_id: UUID,
    class_name: str | None = None,
    limit: int = Query(default=200, ge=1, le=2000),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
):
    if not db.get(AnalysisRun, run_id):
        raise HTTPException(status_code=404, detail="Analysis run not found.")
    query = select(Track).where(Track.analysis_run_id == run_id)
    count_query = select(func.count()).select_from(Track).where(Track.analysis_run_id == run_id)
    if class_name:
        query = query.where(Track.class_name == class_name)
        count_query = count_query.where(Track.class_name == class_name)
    total = db.scalar(count_query) or 0
    rows = db.scalars(query.order_by(Track.first_seen_frame, Track.tracker_track_id).limit(limit).offset(offset)).all()
    return {
        "items": [
            {"id": str(row.id), "analysis_run_id": str(row.analysis_run_id),
             "tracker_track_id": row.tracker_track_id, "global_class_id": row.global_class_id,
             "class_name": row.class_name, "source_model": row.source_model,
             "tracking_mode": row.tracking_mode, "first_seen_frame": row.first_seen_frame,
             "last_seen_frame": row.last_seen_frame, "first_seen_video_ms": row.first_seen_video_ms,
             "last_seen_video_ms": row.last_seen_video_ms,
             "best_registration_number": row.best_registration_number,
             "best_ocr_confidence": row.best_ocr_confidence, "summary": row.summary}
            for row in rows
        ],
        "limit": limit, "offset": offset, "total": total,
    }


@router.get("/{run_id}/zone-occupancy")
def list_run_zone_occupancy(
    run_id: UUID,
    zone_key: str | None = None,
    frame_index: int | None = Query(default=None, ge=0),
    limit: int = Query(default=200, ge=1, le=2000),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
):
    if not db.get(AnalysisRun, run_id):
        raise HTTPException(status_code=404, detail="Analysis run not found.")
    query = select(ZoneOccupancySnapshot).where(ZoneOccupancySnapshot.analysis_run_id == run_id)
    count_query = select(func.count()).select_from(ZoneOccupancySnapshot).where(ZoneOccupancySnapshot.analysis_run_id == run_id)
    if zone_key:
        query = query.where(ZoneOccupancySnapshot.zone_key == zone_key)
        count_query = count_query.where(ZoneOccupancySnapshot.zone_key == zone_key)
    if frame_index is not None:
        query = query.where(ZoneOccupancySnapshot.frame_index == frame_index)
        count_query = count_query.where(ZoneOccupancySnapshot.frame_index == frame_index)
    total = db.scalar(count_query) or 0
    rows = db.scalars(query.order_by(ZoneOccupancySnapshot.frame_index, ZoneOccupancySnapshot.zone_key).limit(limit).offset(offset)).all()
    return {
        "items": [
            {"id": row.id, "analysis_run_id": str(row.analysis_run_id),
             "zone_id": str(row.zone_id) if row.zone_id else None,
             "zone_key": row.zone_key, "zone_name_snapshot": row.zone_name_snapshot,
             "zone_type_snapshot": row.zone_type_snapshot, "config_version": row.config_version,
             "frame_index": row.frame_index, "video_timestamp_ms": row.video_timestamp_ms,
             "person_count": row.person_count, "vehicle_count": row.vehicle_count,
             "occupied": row.occupied, "person_track_ids": row.person_track_ids,
             "vehicles": row.vehicles, "metrics": row.metrics}
            for row in rows
        ],
        "limit": limit, "offset": offset, "total": total,
    }


@router.get("/{run_id}/tracks/{track_id}/observations")
def list_track_observations(
    run_id: UUID,
    track_id: UUID,
    limit: int = Query(default=500, ge=1, le=5000),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
):
    track = db.get(Track, track_id)
    if not track or track.analysis_run_id != run_id:
        raise HTTPException(status_code=404, detail="Track not found in this analysis run.")
    query = select(TrackObservation).where(TrackObservation.track_id == track_id)
    count_query = select(func.count()).select_from(TrackObservation).where(TrackObservation.track_id == track_id)
    total = db.scalar(count_query) or 0
    rows = db.scalars(query.order_by(TrackObservation.frame_index).limit(limit).offset(offset)).all()
    return {
        "track_id": str(track_id),
        "items": [
            {"id": row.id, "frame_index": row.frame_index,
             "video_timestamp_ms": row.video_timestamp_ms, "bbox": row.bbox,
             "center_x": row.center_x, "center_y": row.center_y,
             "footpoint_x": row.footpoint_x, "footpoint_y": row.footpoint_y,
             "instantaneous_speed_px_per_sec": row.instantaneous_speed_px_per_sec,
             "average_speed_px_per_sec": row.average_speed_px_per_sec,
             "speed_variance": row.speed_variance,
             "trajectory_length_px": row.trajectory_length_px,
             "heading_degrees": row.heading_degrees,
             "direction_changes": row.direction_changes,
             "stationary_duration_seconds": row.stationary_duration_seconds,
             "motion_features": row.motion_features}
            for row in rows
        ],
        "limit": limit, "offset": offset, "total": total,
    }
