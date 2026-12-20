from __future__ import annotations

import hashlib
import re
import tempfile
import uuid
from pathlib import Path

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile, status
from sqlalchemy import select
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool

from app.core.cloudinary_storage import (
    CloudinaryStorageError,
    cloudinary_metadata,
    delete_asset as delete_cloudinary_asset,
    upload_file as upload_to_cloudinary,
)
from app.core.storage import ALLOWED_VIDEO_EXTENSIONS, MAX_VIDEO_UPLOAD_BYTES
from app.db.session import get_db
from app.models import AnalysisRun, Camera, CameraCalibrationAsset, MediaAsset, ZoneConfigVersion, AnalysisRunStep

router = APIRouter(prefix="/analysis-runs", tags=["video uploads"])

# Planned processing stages are written at upload time as pending rows. The GPU
# worker and video pipeline update these records as each real stage begins/ends.
PLANNED_UPLOAD_STAGES = (
    ("download_source", "Download uploaded video to GPU worker", "Transfer the registered source video to the inference worker.", 3),
    ("validate_video", "Validate uploaded video", "Read video metadata and verify that the source can be decoded.", 4),
    ("load_camera_zones", "Load camera and zone configuration", "Load the selected camera and enabled polygon-zone configuration.", 5),
    ("register_models", "Register AI model versions", "Record checkpoint hashes, class catalogs and inference settings.", 6),
    ("binary_screening", "Binary anomaly screening", "Classify the complete video as NORMAL or SUSPICIOUS.", 7),
    ("videomae_classification", "14-class VideoMAE classification", "Run only when Stage 1 predicts SUSPICIOUS; otherwise this stage is skipped.", 8),
    ("frame_analysis", "Frame-by-frame AI analysis", "Run detection, tracking, ANPR/OCR, face detection, temporal and zone intelligence.", 9),
    ("write_outputs", "Render annotated video and export reports", "Write annotated video and local analysis reports.", 10),
    ("persist_results", "Finalize database records and evidence", "Register output assets, save final statistics and complete the analysis run.", 11),
)


def _clean_filename(value: str) -> str:
    base = Path(value or "uploaded_video.mp4").name
    base = re.sub(r"[^A-Za-z0-9._-]+", "_", base).strip("._")
    return (base or "uploaded_video.mp4")[:200]


def _cloudinary_public_id(run_id: uuid.UUID, filename: str) -> str:
    folder = re.sub(r"[^A-Za-z0-9_-]+", "-", Path(filename).stem).strip("-") or "video"
    return f"border-surveillance/source-videos/{run_id}/{folder}"


@router.post("/upload", status_code=status.HTTP_201_CREATED)
async def upload_video_for_analysis(
    camera_key: str = Form(..., min_length=1, max_length=64),
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
):
    """Upload a private source video to Cloudinary and queue it for the GPU worker.

    A short-lived local temporary file is used only to calculate the SHA-256 and
    stream the video to Cloudinary. No durable media is kept on Render's disk.
    """
    camera = db.scalar(select(Camera).where(Camera.camera_key == camera_key, Camera.enabled.is_(True)))
    if camera is None:
        raise HTTPException(status_code=404, detail="Camera not found or disabled.")
    zone_config_version = db.scalar(
        select(ZoneConfigVersion)
        .where(ZoneConfigVersion.camera_id == camera.id)
        .order_by(ZoneConfigVersion.config_version.desc())
        .limit(1)
    )
    if zone_config_version is None:
        raise HTTPException(
            status_code=409,
            detail="This camera has no saved zone configuration. Configure the camera in Cameras & Zones before uploading video.",
        )
    calibration_asset = db.scalar(
        select(CameraCalibrationAsset)
        .where(CameraCalibrationAsset.camera_id == camera.id)
        .order_by(CameraCalibrationAsset.calibration_version.desc())
        .limit(1)
    )
    if calibration_asset is None:
        raise HTTPException(
            status_code=409,
            detail="This camera has no saved calibration frame. Open Cameras & Zones, upload a representative video and capture a calibration frame before uploading footage.",
        )

    filename = _clean_filename(file.filename or "uploaded_video.mp4")
    suffix = Path(filename).suffix.lower()
    if suffix not in ALLOWED_VIDEO_EXTENSIONS:
        raise HTTPException(status_code=415, detail=f"Unsupported video extension. Allowed: {', '.join(sorted(ALLOWED_VIDEO_EXTENSIONS))}")

    run_id = uuid.uuid4()
    public_id = _cloudinary_public_id(run_id, filename)
    digest = hashlib.sha256()
    size = 0
    uploaded_asset: dict | None = None
    committed = False

    try:
        with tempfile.TemporaryDirectory(prefix="border-surveillance-upload-") as temp_dir:
            temporary_path = Path(temp_dir) / filename
            with temporary_path.open("wb") as output:
                while True:
                    chunk = await file.read(1024 * 1024)
                    if not chunk:
                        break
                    size += len(chunk)
                    if size > MAX_VIDEO_UPLOAD_BYTES:
                        raise HTTPException(status_code=413, detail=f"Video exceeds the configured {MAX_VIDEO_UPLOAD_BYTES} byte upload limit.")
                    digest.update(chunk)
                    output.write(chunk)

            if size == 0:
                raise HTTPException(status_code=400, detail="Uploaded video is empty.")

            try:
                uploaded_asset = await run_in_threadpool(
                    upload_to_cloudinary,
                    temporary_path,
                    public_id=public_id,
                    resource_type="video",
                )
            except CloudinaryStorageError as exc:
                raise HTTPException(status_code=502, detail=str(exc)) from exc

        # New uploads are queued; only a GPU worker may claim and process them.
        run = AnalysisRun(
            id=run_id,
            camera_id=camera.id,
            zone_config_version_id=zone_config_version.id,
            camera_calibration_asset_id=calibration_asset.id,
            status="queued",
            trigger_type="dashboard_upload",
            source_video_uri=f"cloudinary://{uploaded_asset['public_id']}",
            source_video_filename=filename,
            source_video_sha256=digest.hexdigest(),
            source_video_size_bytes=size,
            pipeline_version="border-ai-engine-m10-worker",
            run_config={
                "submitted_via": "dashboard",
                "upload_storage_provider": "cloudinary",
                "zone_config_version": zone_config_version.config_version,
                "camera_calibration_asset_id": str(calibration_asset.id),
                "camera_calibration_version": calibration_asset.calibration_version,
            },
            model_manifest=[],
        )
        db.add(run)
        db.add(MediaAsset(
            analysis_run_id=run.id,
            camera_id=camera.id,
            asset_type="source_video",
            storage_provider="cloudinary",
            storage_key=uploaded_asset["public_id"],
            original_filename=filename,
            content_type=file.content_type or "video/mp4",
            size_bytes=size,
            sha256=digest.hexdigest(),
            metadata_json={
                "uploaded_via": "dashboard",
                "camera_key": camera_key,
                "cloudinary": cloudinary_metadata(uploaded_asset, resource_type="video"),
            },
        ))
        # Seed the full known processing timeline at upload time. Later worker/pipeline
        # updates upsert these rows by (analysis_run_id, step_key), so the dashboard can
        # show upcoming work as Pending instead of making stages appear only after start.
        db.add_all([
            AnalysisRunStep(
                analysis_run_id=run.id, step_key="upload_received", title="Video uploaded",
                description="The source video was safely received and registered.", step_order=0,
                status="completed", progress_percent=100, current_value=size, total_value=size,
                message=f"{filename} uploaded successfully.", details={"size_bytes": size, "sha256": digest.hexdigest()},
            ),
            AnalysisRunStep(
                analysis_run_id=run.id, step_key="worker_queue", title="Waiting for AI worker",
                description="The job is queued and waiting for a GPU worker to claim it.", step_order=1,
                status="queued", progress_percent=0, message="Waiting for an available AI worker.",
                details={"queue_status": "queued"},
            ),
            *[
                AnalysisRunStep(
                    analysis_run_id=run.id, step_key=key, title=title, description=description,
                    step_order=order, status="pending", progress_percent=0,
                    message="Waiting for earlier stages to complete.", details={"planned": True},
                )
                for key, title, description, order in PLANNED_UPLOAD_STAGES
            ],
        ])
        db.commit()
        committed = True
        db.refresh(run)
        return {
            "analysis_run_id": str(run.id), "status": run.status,
            "camera_key": camera.camera_key, "source_video_filename": filename,
            "source_video_size_bytes": size, "created_at": run.created_at,
            "zone_config_version": zone_config_version.config_version,
            "camera_calibration_version": calibration_asset.calibration_version,
            "message": "Video uploaded to secure media storage and queued for analysis.",
        }
    except HTTPException:
        db.rollback()
        if uploaded_asset and not committed:
            await run_in_threadpool(
                delete_cloudinary_asset,
                uploaded_asset["public_id"],
                resource_type="video",
            )
        raise
    except Exception:
        db.rollback()
        if uploaded_asset and not committed:
            await run_in_threadpool(
                delete_cloudinary_asset,
                uploaded_asset["public_id"],
                resource_type="video",
            )
        raise
    finally:
        await file.close()
