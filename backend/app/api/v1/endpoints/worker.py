from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import FileResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.cloudinary_storage import (
    CloudinaryStorageError,
    build_cloudinary_stream_response,
)
from app.core.storage import UPLOAD_ROOT, safe_child
from app.db.session import get_db
from app.models import AnalysisRun, AnalysisRunStep, Camera, CameraCalibrationAsset, MediaAsset, WorkerNode
from app.schemas.worker import WorkerClaimIn, WorkerHeartbeatIn

router = APIRouter(prefix="/worker", tags=["GPU worker orchestration"])


def _worker_dict(row: WorkerNode, now: datetime) -> dict:
    last = row.last_heartbeat_at
    if last.tzinfo is None:
        last = last.replace(tzinfo=timezone.utc)
    online = (now - last).total_seconds() <= 35
    return {
        "worker_id": row.worker_key, "name": row.name,
        "status": row.status if online else "offline",
        "online": online, "current_analysis_run_id": str(row.current_analysis_run_id) if row.current_analysis_run_id else None,
        "last_heartbeat_at": row.last_heartbeat_at,
        "device_info": row.device_info, "model_manifest": row.model_manifest,
    }


@router.post("/heartbeat")
def worker_heartbeat(payload: WorkerHeartbeatIn, db: Session = Depends(get_db)):
    now = datetime.now(timezone.utc)
    row = db.scalar(select(WorkerNode).where(WorkerNode.worker_key == payload.worker_id).with_for_update())
    if row is None:
        row = WorkerNode(
            worker_key=payload.worker_id, name=payload.name, status=payload.status,
            current_analysis_run_id=payload.current_analysis_run_id,
            last_heartbeat_at=now, device_info=payload.device_info,
            model_manifest=payload.model_manifest,
        )
        db.add(row)
    else:
        row.name = payload.name
        row.status = payload.status
        row.current_analysis_run_id = payload.current_analysis_run_id
        row.last_heartbeat_at = now
        row.device_info = payload.device_info
        if payload.model_manifest:
            row.model_manifest = payload.model_manifest
    if payload.current_analysis_run_id:
        run = db.get(AnalysisRun, payload.current_analysis_run_id)
        if run and run.worker_id == payload.worker_id:
            run.worker_heartbeat_at = now
    db.commit()
    db.refresh(row)
    return {"ok": True, "worker": _worker_dict(row, now)}


@router.post("/jobs/claim")
def claim_next_job(payload: WorkerClaimIn, db: Session = Depends(get_db)):
    now = datetime.now(timezone.utc)
    run = db.scalar(
        select(AnalysisRun)
        .where(AnalysisRun.status == "queued")
        .order_by(AnalysisRun.created_at.asc())
        .with_for_update(skip_locked=True)
        .limit(1)
    )
    if run is None:
        return {"job": None}

    camera = db.get(Camera, run.camera_id)
    calibration = db.get(CameraCalibrationAsset, run.camera_calibration_asset_id) if run.camera_calibration_asset_id else None
    asset = db.scalar(select(MediaAsset).where(
        MediaAsset.analysis_run_id == run.id,
        MediaAsset.asset_type == "source_video",
        MediaAsset.storage_provider.in_(("cloudinary", "upload_volume")),
    ).order_by(MediaAsset.created_at.asc()).limit(1))
    if (camera is None or asset is None or run.zone_config_version is None
            or calibration is None or calibration.camera_id != camera.id):
        run.status = "failed"
        run.error_code = "UPLOAD_CONFIGURATION_MISSING"
        run.error_message = "Queued upload has no source-video asset, camera reference, pinned zone configuration, or matching calibration snapshot."
        run.processing_completed_at = now
        db.commit()
        return {"job": None, "failed_run_id": str(run.id)}

    run.status = "running"
    run.worker_id = payload.worker_id
    run.worker_heartbeat_at = now
    run.processing_started_at = now

    queue_step = db.scalar(select(AnalysisRunStep).where(
        AnalysisRunStep.analysis_run_id == run.id,
        AnalysisRunStep.step_key == "worker_queue",
    ).with_for_update())
    if queue_step:
        queue_step.status = "completed"
        queue_step.progress_percent = 100
        queue_step.message = "An AI worker claimed this job."
        queue_step.started_at = queue_step.started_at or now
        queue_step.completed_at = now

    worker = db.scalar(select(WorkerNode).where(WorkerNode.worker_key == payload.worker_id).with_for_update())
    if worker is None:
        worker = WorkerNode(worker_key=payload.worker_id, name=payload.worker_id, status="busy",
                            current_analysis_run_id=run.id, last_heartbeat_at=now, device_info={})
        db.add(worker)
    else:
        worker.status = "busy"
        worker.current_analysis_run_id = run.id
        worker.last_heartbeat_at = now

    db.add(AnalysisRunStep(
        analysis_run_id=run.id, step_key="worker_ready", title="GPU worker started",
        description="The video was assigned to an available AI worker.", step_order=2,
        status="completed", progress_percent=100, message=f"Claimed by {payload.worker_id}.",
        started_at=now, completed_at=now,
        details={"worker_id": payload.worker_id},
    ))
    db.commit()
    return {"job": {
        "analysis_run_id": str(run.id), "camera_key": camera.camera_key,
        "source_video_filename": run.source_video_filename,
        "source_video_size_bytes": run.source_video_size_bytes,
        "zone_config_version": run.zone_config_version.config_version,
        "camera": {
            "camera_key": camera.camera_key,
            "name": camera.name,
            "location": camera.location,
            "description": camera.description,
            # Use the immutable calibration pinned when this video was uploaded;
            # camera metadata may have been edited while the job was queued.
            "frame_width": calibration.frame_width,
            "frame_height": calibration.frame_height,
            "fps": calibration.fps,
            "calibration_asset_id": str(calibration.id),
            "calibration_version": calibration.calibration_version,
            "enabled": camera.enabled,
        },
        "zone_config": run.zone_config_version.config_payload,
        "worker_id": payload.worker_id,
    }}


@router.get("/jobs/{run_id}/source-video")
def download_job_source_video(
    run_id: UUID,
    worker_id: str,
    request: Request,
    db: Session = Depends(get_db),
):
    run = db.get(AnalysisRun, run_id)
    if run is None:
        raise HTTPException(status_code=404, detail="Analysis run not found.")
    if run.status != "running" or run.worker_id != worker_id:
        raise HTTPException(status_code=409, detail="This job is not currently leased to the requesting worker.")
    asset = db.scalar(select(MediaAsset).where(
        MediaAsset.analysis_run_id == run.id,
        MediaAsset.asset_type == "source_video",
        MediaAsset.storage_provider.in_(("cloudinary", "upload_volume")),
    ).limit(1))
    if asset is None:
        raise HTTPException(status_code=404, detail="Uploaded source video asset not found.")

    if asset.storage_provider == "cloudinary":
        try:
            return build_cloudinary_stream_response(
                storage_key=asset.storage_key,
                metadata_json=asset.metadata_json or {},
                content_type=asset.content_type or "video/mp4",
                filename=asset.original_filename or run.source_video_filename,
                range_header=request.headers.get("range"),
                download=True,
            )
        except CloudinaryStorageError as exc:
            raise HTTPException(status_code=502, detail="Could not retrieve the source video from secure storage.") from exc

    try:
        path = safe_child(UPLOAD_ROOT, asset.storage_key)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="Invalid stored upload key.") from exc
    if not path.is_file():
        raise HTTPException(status_code=404, detail="Uploaded source video file is missing from storage.")
    return FileResponse(path, filename=asset.original_filename or run.source_video_filename,
                        media_type=asset.content_type or "application/octet-stream")
