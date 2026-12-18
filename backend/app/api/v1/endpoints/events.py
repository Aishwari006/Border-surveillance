from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from app.db.session import get_db
from app.models import AnalysisRun, Camera, Event, EventEvidence, MediaAsset, Track, Zone
from app.schemas.events import EventBatchCreate
from app.schemas.ingestion import EvidenceLinkCreate

router = APIRouter(prefix="/events", tags=["events"])


def event_dict(row: Event) -> dict:
    return {
        "id": str(row.id), "analysis_run_id": str(row.analysis_run_id),
        "camera_id": str(row.camera_id), "zone_id": str(row.zone_id) if row.zone_id else None,
        "track_id": str(row.track_id) if row.track_id else None,
        "zone_key_snapshot": row.zone_key_snapshot, "zone_name_snapshot": row.zone_name_snapshot,
        "zone_type_snapshot": row.zone_type_snapshot, "zone_config_version": row.zone_config_version,
        "source_event_key": row.source_event_key, "event_source": row.event_source,
        "event_type": row.event_type, "severity": row.severity, "trigger_reason": row.trigger_reason,
        "class_name": row.class_name, "global_class_id": row.global_class_id,
        "source_model": row.source_model, "source_track_id": row.source_track_id,
        "frame_index": row.frame_index, "frame_number": row.frame_number,
        "video_timestamp_ms": row.video_timestamp_ms, "occurred_at_utc": row.occurred_at_utc,
        "point_x": row.point_x, "point_y": row.point_y,
        "detection_confidence": row.detection_confidence,
        "registration_number": row.registration_number, "ocr_confidence": row.ocr_confidence,
        "details": row.details, "original_payload": row.original_payload,
        "created_at": row.created_at,
    }


@router.post("/batch")
def ingest_event_batch(payload: EventBatchCreate, db: Session = Depends(get_db)):
    run_id = payload.analysis_run_id
    run = db.get(AnalysisRun, run_id)
    if not run:
        raise HTTPException(status_code=404, detail="Analysis run not found.")
    camera = db.get(Camera, run.camera_id)
    inserted_ids: list[str] = []
    duplicate_count = 0

    for item in payload.events:
        raw = item.model_dump(mode="json")
        source_key = item.source_event_key or item.event_id
        if item.camera_id and camera and item.camera_id != camera.camera_key:
            raise HTTPException(status_code=422, detail=f"Event camera_id {item.camera_id} does not match analysis run camera {camera.camera_key}.")

        zone_row = None
        zone_key = item.zone_id
        if zone_key:
            zone_row = db.scalar(select(Zone).where(
                Zone.camera_id == run.camera_id,
                Zone.zone_key == zone_key,
            ))

        track_row = None
        if item.track_id is not None and item.global_class_id is not None and item.source_model:
            track_row = db.scalar(select(Track).where(
                Track.analysis_run_id == run.id,
                Track.tracker_track_id == item.track_id,
                Track.global_class_id == item.global_class_id,
                Track.source_model == item.source_model,
            ))
            # License-plate events carry the associated vehicle's tracker ID,
            # while their event class is global class 80. Resolve the FK to the
            # COCO vehicle track without changing the source ID in the event.
            if track_row is None and item.tracking_mode == "vehicle_track":
                track_row = db.scalar(select(Track).where(
                    Track.analysis_run_id == run.id,
                    Track.tracker_track_id == item.track_id,
                    Track.global_class_id.in_([2, 3, 5, 7]),
                    Track.source_model == "coco",
                ).order_by(Track.global_class_id).limit(1))

        timestamp_ms = round(item.timestamp_sec * 1000) if item.timestamp_sec is not None else None
        point_x = item.point_xy[0] if item.point_xy else None
        point_y = item.point_xy[1] if item.point_xy else None
        frame_number = item.frame_index + 1 if item.frame_index is not None else None
        values = {
            "analysis_run_id": run.id,
            "camera_id": run.camera_id,
            "zone_id": zone_row.id if zone_row else None,
            "zone_config_version_id": run.zone_config_version_id,
            "track_id": track_row.id if track_row else None,
            "zone_key_snapshot": zone_key,
            "zone_name_snapshot": item.zone_name,
            "zone_type_snapshot": item.zone_type,
            "zone_config_version": item.zone_config_version,
            "source_event_key": source_key,
            "event_source": item.event_source,
            "event_type": item.event_type,
            "severity": item.severity,
            "trigger_reason": item.trigger_reason,
            "class_name": item.class_name,
            "global_class_id": item.global_class_id,
            "source_model": item.source_model,
            "source_track_id": item.track_id,
            "frame_index": item.frame_index,
            "frame_number": frame_number,
            "video_timestamp_ms": timestamp_ms,
            # No absolute UTC event time is inferred from video-relative seconds.
            "point_x": point_x,
            "point_y": point_y,
            "detection_confidence": item.detection_confidence,
            "registration_number": item.registration_number,
            "ocr_confidence": item.ocr_confidence,
            "details": raw,
            "original_payload": raw,
        }
        statement = (
            pg_insert(Event)
            .values(**values)
            .on_conflict_do_nothing(constraint="uq_events_run_source_event")
            .returning(Event.id)
        )
        inserted_id = db.scalar(statement)
        if inserted_id:
            inserted_ids.append(str(inserted_id))
        else:
            duplicate_count += 1

    db.commit()
    # Return the database UUID for every source event key, including events
    # already present from a previous retry. The engine uses this map to link
    # its detailed alert records to the canonical event rows.
    source_keys = [item.source_event_key or item.event_id for item in payload.events]
    persisted_rows = db.scalars(select(Event).where(
        Event.analysis_run_id == run.id,
        Event.source_event_key.in_(source_keys),
    )).all()
    event_id_map = {row.source_event_key: str(row.id) for row in persisted_rows}
    return {
        "analysis_run_id": str(run.id),
        "received": len(payload.events),
        "inserted": len(inserted_ids),
        "duplicates_ignored": duplicate_count,
        "event_ids": inserted_ids,
        "event_id_map": event_id_map,
    }


@router.get("")
def list_events(
    camera_key: str | None = None,
    analysis_run_id: UUID | None = None,
    event_type: str | None = None,
    severity: str | None = None,
    zone_key: str | None = None,
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
):
    query = select(Event).join(Camera, Event.camera_id == Camera.id)
    count_query = select(func.count()).select_from(Event).join(Camera, Event.camera_id == Camera.id)
    if camera_key:
        query = query.where(Camera.camera_key == camera_key)
        count_query = count_query.where(Camera.camera_key == camera_key)
    if analysis_run_id:
        query = query.where(Event.analysis_run_id == analysis_run_id)
        count_query = count_query.where(Event.analysis_run_id == analysis_run_id)
    if event_type:
        query = query.where(Event.event_type == event_type)
        count_query = count_query.where(Event.event_type == event_type)
    if severity:
        query = query.where(Event.severity == severity)
        count_query = count_query.where(Event.severity == severity)
    if zone_key:
        query = query.where(Event.zone_key_snapshot == zone_key)
        count_query = count_query.where(Event.zone_key_snapshot == zone_key)
    total = db.scalar(count_query) or 0
    rows = db.scalars(query.order_by(Event.created_at.desc()).limit(limit).offset(offset)).all()
    return {"items": [event_dict(row) for row in rows], "limit": limit, "offset": offset, "total": total}


@router.get("/{event_id}")
def get_event(event_id: UUID, db: Session = Depends(get_db)):
    row = db.get(Event, event_id)
    if not row:
        raise HTTPException(status_code=404, detail="Event not found.")
    return event_dict(row)


@router.post("/{event_id}/evidence")
def link_event_evidence(event_id: UUID, payload: EvidenceLinkCreate, db: Session = Depends(get_db)):
    event = db.get(Event, event_id)
    if not event:
        raise HTTPException(status_code=404, detail="Event not found.")
    asset = db.get(MediaAsset, payload.media_asset_id)
    if not asset:
        raise HTTPException(status_code=404, detail="Media asset not found.")
    if asset.analysis_run_id != event.analysis_run_id:
        raise HTTPException(status_code=422, detail="Evidence asset and event must belong to the same analysis run.")
    inserted = db.scalar(
        pg_insert(EventEvidence)
        .values(event_id=event.id, media_asset_id=asset.id, evidence_role=payload.evidence_role)
        .on_conflict_do_nothing(constraint="uq_event_evidence_pair")
        .returning(EventEvidence.id)
    )
    db.commit()
    return {"event_id": str(event.id), "media_asset_id": str(asset.id),
            "evidence_role": payload.evidence_role, "created": inserted is not None}
