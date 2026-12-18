from __future__ import annotations

from datetime import datetime, timedelta, timezone
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.session import get_db
from app.models import AnalysisRun, AnalysisRunStep
from app.schemas.progress import AnalysisRunStepUpdate

router = APIRouter(prefix="/analysis-runs", tags=["analysis progress"])


def step_dict(row: AnalysisRunStep) -> dict:
    return {
        "id": str(row.id), "analysis_run_id": str(row.analysis_run_id),
        "step_key": row.step_key, "title": row.title, "description": row.description,
        "step_order": row.step_order, "status": row.status,
        "progress_percent": row.progress_percent,
        "current_value": row.current_value, "total_value": row.total_value,
        "message": row.message, "details": row.details,
        "started_at": row.started_at, "completed_at": row.completed_at,
        "duration_ms": row.duration_ms, "updated_at": row.updated_at,
    }


@router.put("/{run_id}/steps/{step_key}")
def upsert_analysis_step(
    run_id: UUID,
    step_key: str,
    payload: AnalysisRunStepUpdate,
    db: Session = Depends(get_db),
):
    if not step_key or len(step_key) > 80 or not all(ch.isalnum() or ch in "-_" for ch in step_key):
        raise HTTPException(status_code=422, detail="step_key may contain only letters, digits, hyphens and underscores.")
    run = db.get(AnalysisRun, run_id)
    if run is None:
        raise HTTPException(status_code=404, detail="Analysis run not found.")
    if payload.worker_id and run.worker_id and payload.worker_id != run.worker_id:
        raise HTTPException(status_code=409, detail="This analysis run is currently leased to another worker.")

    now = datetime.now(timezone.utc)
    row = db.scalar(select(AnalysisRunStep).where(
        AnalysisRunStep.analysis_run_id == run_id,
        AnalysisRunStep.step_key == step_key,
    ).with_for_update())
    values = payload.model_dump(exclude={"worker_id"})
    if row is None:
        row = AnalysisRunStep(
            analysis_run_id=run_id,
            step_key=step_key,
            **values,
        )
        db.add(row)
    else:
        # A resumed worker may legitimately re-run a stage after an interrupted
        # attempt. Its new timestamps and progress replace the previous attempt.
        for key, value in values.items():
            setattr(row, key, value)

    if payload.status == "running" and row.started_at is None:
        row.started_at = now
    if payload.status in {"completed", "skipped", "failed"}:
        if row.started_at is None and payload.status == "skipped":
            row.started_at = now
        row.completed_at = now
        if row.started_at:
            start = row.started_at
            if start.tzinfo is None:
                start = start.replace(tzinfo=timezone.utc)
            row.duration_ms = max(0, int((now - start).total_seconds() * 1000))
        if payload.status == "completed":
            row.progress_percent = 100.0
    if payload.worker_id:
        run.worker_heartbeat_at = now
    db.commit()
    db.refresh(row)
    return step_dict(row)


@router.get("/{run_id}/steps")
def list_analysis_steps(run_id: UUID, db: Session = Depends(get_db)):
    if db.get(AnalysisRun, run_id) is None:
        raise HTTPException(status_code=404, detail="Analysis run not found.")
    rows = db.scalars(select(AnalysisRunStep).where(
        AnalysisRunStep.analysis_run_id == run_id
    ).order_by(AnalysisRunStep.step_order, AnalysisRunStep.created_at)).all()
    return {"analysis_run_id": str(run_id), "items": [step_dict(row) for row in rows]}
