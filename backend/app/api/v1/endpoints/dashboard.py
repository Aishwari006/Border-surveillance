from __future__ import annotations

from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db.session import get_db
from app.models import Alert, AnalysisRun, Camera, Detection, Event, WorkerNode
from app.api.v1.endpoints.alerts import alert_dict
from app.api.v1.endpoints.analyses import analysis_dict
from app.api.v1.endpoints.events import event_dict

router = APIRouter(prefix="/dashboard", tags=["dashboard overview"])


@router.get("/overview")
def dashboard_overview(db: Session = Depends(get_db)):
    now = datetime.now(timezone.utc)
    total_cameras = db.scalar(select(func.count()).select_from(Camera)) or 0
    enabled_cameras = db.scalar(select(func.count()).select_from(Camera).where(Camera.enabled.is_(True))) or 0
    total_runs = db.scalar(select(func.count()).select_from(AnalysisRun)) or 0
    run_counts = {
        status: db.scalar(select(func.count()).select_from(AnalysisRun).where(AnalysisRun.status == status)) or 0
        for status in ("queued", "running", "completed", "failed", "cancelled")
    }
    active_alert_filter = Alert.status.in_(["new", "acknowledged", "investigating"])
    open_alerts = db.scalar(select(func.count()).select_from(Alert).where(active_alert_filter)) or 0
    critical_open_alerts = db.scalar(select(func.count()).select_from(Alert).where(active_alert_filter, Alert.priority == "critical")) or 0
    detection_total = db.scalar(select(func.count()).select_from(Detection)) or 0
    event_total = db.scalar(select(func.count()).select_from(Event)) or 0
    cameras = db.scalars(select(Camera).order_by(Camera.camera_key)).all()
    recent_runs = db.scalars(select(AnalysisRun).order_by(AnalysisRun.created_at.desc()).limit(8)).all()
    recent_alerts = db.scalars(select(Alert).order_by(Alert.created_at.desc()).limit(8)).all()
    recent_events = db.scalars(select(Event).order_by(Event.created_at.desc()).limit(8)).all()
    workers = db.scalars(select(WorkerNode).order_by(WorkerNode.last_heartbeat_at.desc())).all()
    event_type_rows = db.execute(select(Event.event_type, func.count()).group_by(Event.event_type).order_by(func.count().desc()).limit(8)).all()
    severity_rows = db.execute(select(Event.severity, func.count()).group_by(Event.severity)).all()
    priority_rows = db.execute(select(Alert.priority, func.count()).group_by(Alert.priority)).all()

    # Resolve camera names for the compact cards and tables without adding a frontend DB dependency.
    camera_by_id = {str(row.id): row for row in cameras}
    run_items = []
    for row in recent_runs:
        item = analysis_dict(row)
        camera = camera_by_id.get(str(row.camera_id))
        item["camera_key"] = camera.camera_key if camera else None
        item["camera_name"] = camera.name if camera else None
        run_items.append(item)
    alert_items = []
    for row in recent_alerts:
        item = alert_dict(row)
        camera = camera_by_id.get(str(row.camera_id))
        item["camera_key"] = camera.camera_key if camera else None
        item["camera_name"] = camera.name if camera else None
        alert_items.append(item)
    event_items = []
    for row in recent_events:
        item = event_dict(row)
        camera = camera_by_id.get(str(row.camera_id))
        item["camera_key"] = camera.camera_key if camera else None
        item["camera_name"] = camera.name if camera else None
        event_items.append(item)

    return {
        "generated_at": now,
        "metrics": {
            "total_cameras": total_cameras, "enabled_cameras": enabled_cameras,
            "total_runs": total_runs, "runs_by_status": run_counts,
            "open_alerts": open_alerts, "critical_open_alerts": critical_open_alerts,
            "total_detections": detection_total, "total_events": event_total,
        },
        "cameras": [
            {"id": str(c.id), "camera_key": c.camera_key, "name": c.name,
             "location": c.location, "enabled": c.enabled,
             "frame_width": c.frame_width, "frame_height": c.frame_height, "fps": c.fps}
            for c in cameras
        ],
        "workers": [
            {"worker_id": w.worker_key, "name": w.name,
             "status": w.status if (now - (w.last_heartbeat_at.replace(tzinfo=timezone.utc) if w.last_heartbeat_at.tzinfo is None else w.last_heartbeat_at)).total_seconds() <= 35 else "offline",
             "online": (now - (w.last_heartbeat_at.replace(tzinfo=timezone.utc) if w.last_heartbeat_at.tzinfo is None else w.last_heartbeat_at)).total_seconds() <= 35,
             "current_analysis_run_id": str(w.current_analysis_run_id) if w.current_analysis_run_id else None,
             "last_heartbeat_at": w.last_heartbeat_at, "device_info": w.device_info}
            for w in workers
        ],
        "recent_runs": run_items,
        "recent_alerts": alert_items,
        "recent_events": event_items,
        "events_by_type": [{"name": name, "value": count} for name, count in event_type_rows],
        "events_by_severity": [{"name": name, "value": count} for name, count in severity_rows],
        "alerts_by_priority": [{"name": name, "value": count} for name, count in priority_rows],
    }
