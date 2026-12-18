from __future__ import annotations

import math
from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import case, func, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from app.db.session import get_db
from app.models import (
    AnalysisRun, Camera, Detection, Track, TrackObservation,
    Zone, ZoneOccupancySnapshot,
)
from app.schemas.ingestion import FrameBatchCreate, TrackSummaryBatchCreate

router = APIRouter(prefix="/analysis-runs", tags=["AI engine ingestion"])


def _finite_float(value: Any, field_name: str) -> float:
    try:
        result = float(value)
    except (TypeError, ValueError) as exc:
        raise HTTPException(status_code=422, detail=f"Invalid numeric value for {field_name}.") from exc
    if not math.isfinite(result):
        raise HTTPException(status_code=422, detail=f"Non-finite numeric value for {field_name}.")
    return result


def _bbox(item: dict[str, Any]) -> list[float]:
    values = item.get("bbox_xyxy")
    if not isinstance(values, (list, tuple)) or len(values) != 4:
        raise HTTPException(status_code=422, detail="Each detection must contain bbox_xyxy=[x1,y1,x2,y2].")
    result = [_finite_float(value, "bbox_xyxy") for value in values]
    if result[2] < result[0] or result[3] < result[1]:
        raise HTTPException(status_code=422, detail="Detection bbox coordinates are not ordered x1<=x2, y1<=y2.")
    return result


def _upsert_track(
    db: Session,
    *,
    run_id: UUID,
    item: dict[str, Any],
    frame_index: int,
    timestamp_ms: int,
) -> UUID:
    tracker_id = int(item["track_id"])
    global_class_id = int(item["global_class_id"])
    class_name = str(item["class_name"])
    source_model = str(item.get("source_model") or "coco")
    values = {
        "analysis_run_id": run_id,
        "tracker_track_id": tracker_id,
        "global_class_id": global_class_id,
        "class_name": class_name,
        "source_model": source_model,
        "tracking_mode": str(item.get("tracking_mode") or "bytetrack"),
        "first_seen_frame": frame_index,
        "last_seen_frame": frame_index,
        "first_seen_video_ms": timestamp_ms,
        "last_seen_video_ms": timestamp_ms,
        "summary": {},
    }
    excluded = pg_insert(Track).excluded
    statement = pg_insert(Track).values(**values).on_conflict_do_update(
        constraint="uq_tracks_run_model_class_tracker_id",
        set_={
            "first_seen_frame": case(
                (Track.first_seen_frame.is_(None), excluded.first_seen_frame),
                else_=func.least(Track.first_seen_frame, excluded.first_seen_frame),
            ),
            "last_seen_frame": case(
                (Track.last_seen_frame.is_(None), excluded.last_seen_frame),
                else_=func.greatest(Track.last_seen_frame, excluded.last_seen_frame),
            ),
            "first_seen_video_ms": case(
                (Track.first_seen_video_ms.is_(None), excluded.first_seen_video_ms),
                else_=func.least(Track.first_seen_video_ms, excluded.first_seen_video_ms),
            ),
            "last_seen_video_ms": case(
                (Track.last_seen_video_ms.is_(None), excluded.last_seen_video_ms),
                else_=func.greatest(Track.last_seen_video_ms, excluded.last_seen_video_ms),
            ),
        },
    ).returning(Track.id)
    track_uuid = db.scalar(statement)
    if track_uuid is None:
        raise RuntimeError(f"Unable to persist track {tracker_id} ({class_name}).")
    return track_uuid


def _detection_values(
    *, run_id: UUID, frame_index: int, timestamp_ms: int,
    item: dict[str, Any], source_record_key: str,
    track_uuid: UUID | None = None,
    associated_vehicle_track_uuid: UUID | None = None,
    source_track_id: int | None = None,
) -> dict[str, Any]:
    x1, y1, x2, y2 = _bbox(item)
    point = item.get("footpoint") or item.get("point_xy")
    if not isinstance(point, (list, tuple)) or len(point) < 2:
        point = [(x1 + x2) / 2.0, (y1 + y2) / 2.0]
    point_x = _finite_float(point[0], "point_x")
    point_y = _finite_float(point[1], "point_y")
    confidence = _finite_float(item.get("confidence", 0.0), "confidence")
    if not 0.0 <= confidence <= 1.0:
        raise HTTPException(status_code=422, detail="Detection confidence must be in [0, 1].")
    return {
        "analysis_run_id": run_id,
        "source_record_key": source_record_key,
        "track_id": track_uuid,
        "associated_vehicle_track_id": associated_vehicle_track_uuid,
        "frame_index": frame_index,
        "video_timestamp_ms": timestamp_ms,
        "class_name": str(item.get("class_name") or "unknown"),
        "global_class_id": int(item.get("global_class_id", 0)),
        "model_class_id": item.get("model_class_id"),
        "source_model": str(item.get("source_model") or "unknown"),
        "confidence": confidence,
        "x1": x1, "y1": y1, "x2": x2, "y2": y2,
        "point_x": point_x, "point_y": point_y,
        "source_track_id": source_track_id,
        "registration_number": item.get("registration_number"),
        "ocr_confidence": item.get("ocr_confidence"),
        "raw_payload": item,
    }


@router.post("/{run_id}/frames/batch")
def ingest_frame_batch(
    run_id: UUID,
    payload: FrameBatchCreate,
    db: Session = Depends(get_db),
):
    """Persist detections, tracks, track observations and zone occupancy in one transaction.

    Each frame/detection is assigned a deterministic record key based on its
    analysis run, frame, source type and within-frame index. Retrying a batch
    therefore does not create duplicate detection rows.
    """
    run = db.get(AnalysisRun, run_id)
    if not run:
        raise HTTPException(status_code=404, detail="Analysis run not found.")
    camera = db.get(Camera, run.camera_id)
    if not camera:
        raise HTTPException(status_code=409, detail="Analysis run camera no longer exists.")

    inserted_detection_count = 0
    received_detection_count = 0
    observation_count = 0
    occupancy_count = 0
    track_count = 0

    try:
        for frame in payload.frames:
            frame_index = int(frame.frame_index)
            timestamp_ms = int(round(float(frame.timestamp_sec) * 1000.0))
            track_lookup: dict[tuple[str, int], UUID] = {}
            objects = frame.tracked_objects
            plates = frame.license_plates
            faces = frame.faces

            # 1. Upsert tracked COCO objects before inserting their detections.
            for obj in objects:
                tracker_id = obj.get("track_id")
                if tracker_id is None:
                    continue
                track_uuid = _upsert_track(
                    db, run_id=run.id, item=obj,
                    frame_index=frame_index, timestamp_ms=timestamp_ms,
                )
                key = (str(obj.get("class_name", "unknown")), int(tracker_id))
                track_lookup[key] = track_uuid
                track_count += 1

            # 2. Persist all observed detections: COCO, license plates and faces.
            detection_rows: list[dict[str, Any]] = []
            for index, obj in enumerate(objects):
                tracker_id = obj.get("track_id")
                track_uuid = None
                if tracker_id is not None:
                    track_uuid = track_lookup.get((str(obj.get("class_name", "unknown")), int(tracker_id)))
                detection_rows.append(_detection_values(
                    run_id=run.id, frame_index=frame_index, timestamp_ms=timestamp_ms,
                    item=obj, source_record_key=f"{frame_index}:object:{index}",
                    track_uuid=track_uuid,
                    source_track_id=int(tracker_id) if tracker_id is not None else None,
                ))

            for index, plate in enumerate(plates):
                vehicle_track_uuid = None
                vehicle_track_id = plate.get("vehicle_track_id")
                associated_class = plate.get("associated_vehicle_class")
                if vehicle_track_id is not None and associated_class:
                    vehicle_track_uuid = track_lookup.get((str(associated_class), int(vehicle_track_id)))
                    if vehicle_track_uuid:
                        registration = str(plate.get("registration_number") or "").strip()
                        ocr_confidence = plate.get("ocr_confidence")
                        update_values: dict[str, Any] = {}
                        if registration:
                            update_values["best_registration_number"] = registration
                        if ocr_confidence is not None:
                            update_values["best_ocr_confidence"] = float(ocr_confidence)
                        if update_values:
                            db.query(Track).filter(Track.id == vehicle_track_uuid).update(
                                update_values, synchronize_session=False
                            )
                detection_rows.append(_detection_values(
                    run_id=run.id, frame_index=frame_index, timestamp_ms=timestamp_ms,
                    item=plate, source_record_key=f"{frame_index}:plate:{index}",
                    associated_vehicle_track_uuid=vehicle_track_uuid,
                    source_track_id=int(vehicle_track_id) if vehicle_track_id is not None else None,
                ))

            for index, face in enumerate(faces):
                detection_rows.append(_detection_values(
                    run_id=run.id, frame_index=frame_index, timestamp_ms=timestamp_ms,
                    item=face, source_record_key=f"{frame_index}:face:{index}",
                ))

            received_detection_count += len(detection_rows)
            if detection_rows:
                inserted_ids = db.scalars(
                    pg_insert(Detection)
                    .values(detection_rows)
                    .on_conflict_do_nothing(constraint="uq_detections_run_source_record")
                    .returning(Detection.id)
                ).all()
                inserted_detection_count += len(inserted_ids)

            # 3. Persist one track observation per tracked object/frame.
            feature_map = frame.temporal_features or {}
            for obj in objects:
                tracker_id = obj.get("track_id")
                if tracker_id is None:
                    continue
                class_name = str(obj.get("class_name", "unknown"))
                track_uuid = track_lookup.get((class_name, int(tracker_id)))
                if track_uuid is None:
                    continue
                x1, y1, x2, y2 = _bbox(obj)
                center_x, center_y = (x1 + x2) / 2.0, (y1 + y2) / 2.0
                footpoint = obj.get("footpoint") or [center_x, y2]
                features = feature_map.get(f"{class_name}:{int(tracker_id)}", {})
                observation = {
                    "analysis_run_id": run.id,
                    "track_id": track_uuid,
                    "frame_index": frame_index,
                    "video_timestamp_ms": timestamp_ms,
                    "bbox": [x1, y1, x2, y2],
                    "center_x": center_x,
                    "center_y": center_y,
                    "footpoint_x": _finite_float(footpoint[0], "footpoint_x"),
                    "footpoint_y": _finite_float(footpoint[1], "footpoint_y"),
                    "instantaneous_speed_px_per_sec": features.get("instantaneous_speed_px_per_sec"),
                    "average_speed_px_per_sec": features.get("average_speed_px_per_sec"),
                    "speed_variance": features.get("speed_variance_px2_per_sec2"),
                    "trajectory_length_px": features.get("trajectory_length_px"),
                    "heading_degrees": features.get("heading_deg"),
                    "direction_changes": features.get("direction_changes"),
                    "stationary_duration_seconds": features.get("stationary_duration_sec"),
                    "motion_features": features,
                }
                db.execute(
                    pg_insert(TrackObservation).values(**observation).on_conflict_do_update(
                        constraint="uq_track_observation_track_frame",
                        set_={key: value for key, value in observation.items()
                              if key not in {"analysis_run_id", "track_id", "frame_index"}},
                    )
                )
                observation_count += 1

            # 4. Persist joined crowd + vehicle occupancy snapshots per zone/frame.
            crowd_by_zone = {str(item["zone_id"]): item for item in frame.crowd_analysis if item.get("zone_id")}
            vehicles_by_zone = {str(item["zone_id"]): item for item in frame.vehicle_presence if item.get("zone_id")}
            zone_keys = sorted(set(crowd_by_zone) | set(vehicles_by_zone))
            if zone_keys:
                zone_rows = db.scalars(select(Zone).where(
                    Zone.camera_id == run.camera_id,
                    Zone.zone_key.in_(zone_keys),
                )).all()
                zones_by_key = {zone.zone_key: zone for zone in zone_rows}
                for zone_key in zone_keys:
                    crowd = crowd_by_zone.get(zone_key, {})
                    vehicle = vehicles_by_zone.get(zone_key, {})
                    zone_row = zones_by_key.get(zone_key)
                    person_count = int(crowd.get("person_count", 0) or 0)
                    vehicle_count = int(vehicle.get("vehicle_count", 0) or 0)
                    occupancy = {
                        "analysis_run_id": run.id,
                        "zone_id": zone_row.id if zone_row else None,
                        "zone_key": zone_key,
                        "zone_name_snapshot": str(
                            crowd.get("zone_name") or vehicle.get("zone_name")
                            or (zone_row.name if zone_row else zone_key)
                        ),
                        "zone_type_snapshot": str(
                            vehicle.get("zone_type") or (zone_row.zone_type if zone_row else "monitored")
                        ),
                        "config_version": frame.zone_config_version,
                        "frame_index": frame_index,
                        "video_timestamp_ms": timestamp_ms,
                        "person_count": person_count,
                        "vehicle_count": vehicle_count,
                        "occupied": bool(person_count > 0 or vehicle_count > 0),
                        "person_track_ids": crowd.get("person_track_ids", []),
                        "vehicles": vehicle.get("vehicles", []),
                        "metrics": {
                            "crowd": crowd,
                            "vehicle_presence": vehicle,
                        },
                    }
                    db.execute(
                        pg_insert(ZoneOccupancySnapshot).values(**occupancy).on_conflict_do_update(
                            constraint="uq_zone_occupancy_run_zone_frame",
                            set_={key: value for key, value in occupancy.items()
                                  if key not in {"analysis_run_id", "zone_key", "frame_index"}},
                        )
                    )
                    occupancy_count += 1

        db.commit()
    except Exception:
        db.rollback()
        raise

    return {
        "analysis_run_id": str(run.id),
        "frames_received": len(payload.frames),
        "detections_received": received_detection_count,
        "detections_inserted": inserted_detection_count,
        "detections_duplicates_ignored": received_detection_count - inserted_detection_count,
        "track_rows_seen": track_count,
        "track_observations_upserted": observation_count,
        "zone_occupancy_snapshots_upserted": occupancy_count,
    }


@router.post("/{run_id}/tracks/summary")
def upsert_track_summaries(
    run_id: UUID,
    payload: TrackSummaryBatchCreate,
    db: Session = Depends(get_db),
):
    run = db.get(AnalysisRun, run_id)
    if not run:
        raise HTTPException(status_code=404, detail="Analysis run not found.")
    updated = 0
    missing: list[dict[str, Any]] = []
    for item in payload.tracks:
        row = db.scalar(select(Track).where(
            Track.analysis_run_id == run.id,
            Track.tracker_track_id == item.tracker_track_id,
            Track.class_name == item.class_name,
            Track.source_model == item.source_model,
        ))
        if row is None:
            missing.append({"tracker_track_id": item.tracker_track_id, "class_name": item.class_name})
            continue
        values = item.model_dump(exclude={"tracker_track_id", "class_name", "source_model", "first_seen_frame", "last_seen_frame", "first_seen_video_ms", "last_seen_video_ms", "best_registration_number", "best_ocr_confidence", "summary"})
        if item.first_seen_frame is not None:
            row.first_seen_frame = item.first_seen_frame
        if item.last_seen_frame is not None:
            row.last_seen_frame = item.last_seen_frame
        if item.first_seen_video_ms is not None:
            row.first_seen_video_ms = item.first_seen_video_ms
        if item.last_seen_video_ms is not None:
            row.last_seen_video_ms = item.last_seen_video_ms
        if item.best_registration_number:
            row.best_registration_number = item.best_registration_number
        if item.best_ocr_confidence is not None:
            row.best_ocr_confidence = item.best_ocr_confidence
        row.summary = {**(row.summary or {}), **item.summary}
        updated += 1
    db.commit()
    return {"analysis_run_id": str(run.id), "updated": updated, "missing_tracks": missing}
