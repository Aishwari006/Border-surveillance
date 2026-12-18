from __future__ import annotations

from datetime import datetime, timezone
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session, selectinload

from app.db.session import get_db
from app.models import Alert, AlertEvent, AlertEvidence, AlertStatusHistory, AnalysisRun, Camera, Event, MediaAsset
from app.schemas.alerts import AlertCreate, AlertStatusUpdate
from app.schemas.ingestion import EvidenceLinkCreate
from sqlalchemy.dialects.postgresql import insert as pg_insert
from app.api.v1.endpoints.events import event_dict

router = APIRouter(prefix="/alerts", tags=["alerts"])


def alert_dict(row: Alert) -> dict:
    return {
        "id": str(row.id), "analysis_run_id": str(row.analysis_run_id),
        "camera_id": str(row.camera_id), "zone_id": str(row.zone_id) if row.zone_id else None,
        "zone_key_snapshot": row.zone_key_snapshot, "zone_name_snapshot": row.zone_name_snapshot,
        "zone_type_snapshot": row.zone_type_snapshot,
        "primary_event_id": str(row.primary_event_id) if row.primary_event_id else None,
        "title": row.title, "description": row.description, "cause": row.cause,
        "priority": row.priority, "status": row.status,
        "deduplication_key": row.deduplication_key,
        "occurrence_count": row.occurrence_count,
        "first_seen_video_ms": row.first_seen_video_ms,
        "last_seen_video_ms": row.last_seen_video_ms,
        "first_seen_at_utc": row.first_seen_at_utc,
        "last_seen_at_utc": row.last_seen_at_utc,
        "details": row.details, "explanation_version": row.explanation_version,
        "created_at": row.created_at, "updated_at": row.updated_at,
    }


@router.post("", status_code=status.HTTP_201_CREATED)
def create_or_update_alert(payload: AlertCreate, response: Response, db: Session = Depends(get_db)):
    run = db.get(AnalysisRun, payload.analysis_run_id)
    if not run:
        raise HTTPException(status_code=404, detail="Analysis run not found.")
    unique_ids = list(dict.fromkeys(payload.related_event_ids))
    loaded_events = db.scalars(select(Event).where(
        Event.id.in_(unique_ids), Event.analysis_run_id == run.id
    )).all()
    events_by_id = {event.id: event for event in loaded_events}
    if len(events_by_id) != len(unique_ids):
        raise HTTPException(status_code=422, detail="One or more related events do not belong to this analysis run or do not exist.")
    # Preserve the caller's event order so the designated first event is the primary cause.
    events = [events_by_id[event_id] for event_id in unique_ids]
    if not events:
        raise HTTPException(status_code=422, detail="At least one related event is required.")

    primary = events[0]
    # Serialize alert creation for a camera. This closes the read-then-insert
    # race when two requests try to create the same active deduplication key.
    db.scalar(select(Camera).where(Camera.id == run.camera_id).with_for_update())

    # Track IDs are scoped to an analysis run. Prefix the caller-provided key
    # with the run UUID so track 14 in another video cannot merge into this alert.
    effective_deduplication_key = f"{run.id}:{payload.deduplication_key}"
    active = db.scalar(select(Alert).where(
        Alert.camera_id == run.camera_id,
        Alert.deduplication_key == effective_deduplication_key,
        Alert.status.in_(["new", "acknowledged", "investigating"]),
    ).with_for_update())

    video_times = [event.video_timestamp_ms for event in events if event.video_timestamp_ms is not None]
    utc_times = [event.occurred_at_utc for event in events if event.occurred_at_utc is not None]
    now = datetime.now(timezone.utc)

    if active:
        response.status_code = status.HTTP_200_OK
        existing_links = set(db.scalars(select(AlertEvent.event_id).where(
            AlertEvent.alert_id == active.id,
            AlertEvent.event_id.in_(unique_ids),
        )).all())
        new_events = [event for event in events if event.id not in existing_links]
        for event in new_events:
            db.add(AlertEvent(alert_id=active.id, event_id=event.id, relationship_type="related"))
        active.occurrence_count += len(new_events)
        priority_rank = {"low": 1, "medium": 2, "high": 3, "critical": 4}
        if priority_rank[payload.priority] > priority_rank[active.priority]:
            active.priority = payload.priority
        if video_times:
            active.last_seen_video_ms = max(video_times + ([active.last_seen_video_ms] if active.last_seen_video_ms is not None else []))
        if utc_times:
            active.last_seen_at_utc = max(utc_times + ([active.last_seen_at_utc] if active.last_seen_at_utc else []))
        active.details = {**(active.details or {}), **payload.details}
        active.title = payload.title
        active.description = payload.description
        active.cause = payload.cause
        db.commit()
        db.refresh(active)
        return {"created": False, "deduplicated": True, "new_related_events": len(new_events), "alert": alert_dict(active)}

    alert = Alert(
        analysis_run_id=run.id,
        camera_id=run.camera_id,
        zone_id=primary.zone_id,
        zone_key_snapshot=primary.zone_key_snapshot,
        zone_name_snapshot=primary.zone_name_snapshot,
        zone_type_snapshot=primary.zone_type_snapshot,
        primary_event_id=primary.id,
        title=payload.title,
        description=payload.description,
        cause=payload.cause,
        priority=payload.priority,
        status="new",
        deduplication_key=effective_deduplication_key,
        occurrence_count=len(events),
        first_seen_video_ms=min(video_times) if video_times else None,
        last_seen_video_ms=max(video_times) if video_times else None,
        first_seen_at_utc=min(utc_times) if utc_times else None,
        last_seen_at_utc=max(utc_times) if utc_times else None,
        details=payload.details,
        explanation_version=payload.explanation_version,
    )
    db.add(alert)
    db.flush()
    for index, event in enumerate(events):
        db.add(AlertEvent(
            alert_id=alert.id,
            event_id=event.id,
            relationship_type="trigger" if index == 0 else "related",
        ))
    db.add(AlertStatusHistory(
        alert_id=alert.id,
        previous_status=None,
        new_status="new",
        changed_by=payload.changed_by,
        reason="Alert created by event management service.",
        change_metadata={"related_event_count": len(events)},
    ))
    db.commit()
    db.refresh(alert)
    return {"created": True, "deduplicated": False, "alert": alert_dict(alert)}


@router.get("")
def list_alerts(
    camera_key: str | None = None,
    priority: str | None = None,
    alert_status: str | None = Query(default=None, alias="status"),
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
):
    query = select(Alert).join(Camera, Alert.camera_id == Camera.id)
    count_query = select(func.count()).select_from(Alert).join(Camera, Alert.camera_id == Camera.id)
    if camera_key:
        query = query.where(Camera.camera_key == camera_key)
        count_query = count_query.where(Camera.camera_key == camera_key)
    if priority:
        query = query.where(Alert.priority == priority)
        count_query = count_query.where(Alert.priority == priority)
    if alert_status:
        query = query.where(Alert.status == alert_status)
        count_query = count_query.where(Alert.status == alert_status)
    total = db.scalar(count_query) or 0
    rows = db.scalars(query.order_by(Alert.created_at.desc()).limit(limit).offset(offset)).all()
    return {"items": [alert_dict(row) for row in rows], "limit": limit, "offset": offset, "total": total}


@router.get("/{alert_id}")
def get_alert(alert_id: UUID, db: Session = Depends(get_db)):
    row = db.scalar(select(Alert).where(Alert.id == alert_id).options(
        selectinload(Alert.events), selectinload(Alert.status_history)
    ))
    if not row:
        raise HTTPException(status_code=404, detail="Alert not found.")
    linked_event_ids = [link.event_id for link in row.events]
    linked_events = db.scalars(select(Event).where(Event.id.in_(linked_event_ids))).all() if linked_event_ids else []
    history = sorted(row.status_history, key=lambda item: item.created_at)
    return {
        **alert_dict(row),
        "related_events": [event_dict(event) for event in linked_events],
        "status_history": [
            {"id": str(item.id), "previous_status": item.previous_status,
             "new_status": item.new_status, "changed_by": item.changed_by,
             "reason": item.reason, "change_metadata": item.change_metadata,
             "created_at": item.created_at}
            for item in history
        ],
    }


@router.patch("/{alert_id}/status")
def update_alert_status(alert_id: UUID, payload: AlertStatusUpdate, db: Session = Depends(get_db)):
    row = db.scalar(select(Alert).where(Alert.id == alert_id).with_for_update())
    if not row:
        raise HTTPException(status_code=404, detail="Alert not found.")
    previous = row.status
    if previous != payload.status:
        row.status = payload.status
        db.add(AlertStatusHistory(
            alert_id=row.id,
            previous_status=previous,
            new_status=payload.status,
            changed_by=payload.changed_by,
            reason=payload.reason,
            change_metadata=payload.change_metadata,
        ))
        db.commit()
        db.refresh(row)
    return {"changed": previous != payload.status, "alert": alert_dict(row)}


@router.post("/{alert_id}/evidence")
def link_alert_evidence(alert_id: UUID, payload: EvidenceLinkCreate, db: Session = Depends(get_db)):
    alert = db.get(Alert, alert_id)
    if not alert:
        raise HTTPException(status_code=404, detail="Alert not found.")
    asset = db.get(MediaAsset, payload.media_asset_id)
    if not asset:
        raise HTTPException(status_code=404, detail="Media asset not found.")
    if asset.analysis_run_id != alert.analysis_run_id:
        raise HTTPException(status_code=422, detail="Evidence asset and alert must belong to the same analysis run.")
    inserted = db.scalar(
        pg_insert(AlertEvidence)
        .values(alert_id=alert.id, media_asset_id=asset.id, evidence_role=payload.evidence_role)
        .on_conflict_do_nothing(constraint="uq_alert_evidence_pair")
        .returning(AlertEvidence.id)
    )
    db.commit()
    return {"alert_id": str(alert.id), "media_asset_id": str(asset.id),
            "evidence_role": payload.evidence_role, "created": inserted is not None}
