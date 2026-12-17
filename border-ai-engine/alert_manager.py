"""Detailed alert creation, duplicate grouping, printing and JSON persistence.

This module consumes the event dictionaries already emitted by:
- IntrusionDetector
- LoiteringDetector
- CrowdAnalyzer

It can also consume the report returned by TwoStageAnomalyPipeline.

It does not run inference or modify detector decisions. It enriches source events
with camera/video/frame context, a human-readable cause, relevant detections,
and optional frame snapshots.
"""
from __future__ import annotations

import json
import re
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


_ACTIVE_STATUSES = {"NEW", "ACKNOWLEDGED", "INVESTIGATING"}
_PRIORITY_RANK = {"LOW": 1, "MEDIUM": 2, "HIGH": 3, "CRITICAL": 4}

_EVENT_TITLES = {
    "restricted_zone_entry": "Restricted Zone Entry",
    "restricted_zone_presence": "Restricted Zone Presence",
    "restricted_zone_loitering": "Restricted Zone Loitering",
    "monitored_zone_entry": "Monitored Zone Entry",
    "monitored_zone_presence": "Monitored Zone Presence",
    "monitored_zone_loitering": "Monitored Zone Loitering",
    "unusual_vehicle_stop": "Unusual Vehicle Stop",
    "crowd_buildup": "Crowd Buildup",
    "video_suspicious_activity": "Suspicious Video Classification",
    "anomaly_classification_disagreement": "Anomaly Classification Needs Review",
}


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


def _json_safe(value: Any) -> Any:
    """Convert common path/NumPy-like values into JSON-safe Python values."""
    if isinstance(value, Path):
        return str(value)
    if isinstance(value, dict):
        return {str(key): _json_safe(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_json_safe(item) for item in value]
    # NumPy scalar support without importing NumPy in this module.
    if hasattr(value, "item") and callable(value.item):
        try:
            return _json_safe(value.item())
        except (ValueError, TypeError):
            pass
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    return str(value)


def _timecode(seconds: float | None) -> str | None:
    if seconds is None:
        return None
    seconds = max(0.0, float(seconds))
    milliseconds = int(round(seconds * 1000.0))
    hours, remainder = divmod(milliseconds, 3_600_000)
    minutes, remainder = divmod(remainder, 60_000)
    whole_seconds, millis = divmod(remainder, 1000)
    return f"{hours:02d}:{minutes:02d}:{whole_seconds:02d}.{millis:03d}"


def _safe_float(value: Any) -> float | None:
    try:
        result = float(value)
    except (TypeError, ValueError):
        return None
    return result if result == result and abs(result) != float("inf") else None


def _safe_int(value: Any) -> int | None:
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _normalise_priority(severity: Any, fallback: str = "MEDIUM") -> str:
    value = str(severity or fallback).strip().upper()
    if value in _PRIORITY_RANK:
        return value
    if value in {"INFO", "INFORMATIONAL"}:
        return "LOW"
    return fallback


def _cause_explanation(event: dict[str, Any]) -> str:
    """Build an explainable sentence using fields actually emitted by detectors."""
    event_type = str(event.get("event_type", "security_event"))
    class_name = str(event.get("class_name") or "object")
    track_id = event.get("track_id")
    track_text = f" (track ID {track_id})" if track_id is not None else ""
    zone_name = str(event.get("zone_name") or event.get("zone_id") or "configured zone")
    zone_type = str(event.get("zone_type") or "unknown")
    trigger = str(event.get("trigger_reason") or "detector rule was met")

    if event_type == "restricted_zone_entry":
        return (
            f"A {class_name}{track_text} transitioned from outside to inside "
            f"the restricted zone '{zone_name}'. The intrusion detector recorded "
            f"the transition ({trigger})."
        )
    if event_type == "restricted_zone_presence":
        return (
            f"A {class_name}{track_text} was observed inside the restricted zone "
            f"'{zone_name}'. The detector recorded an initial/uncertain presence "
            f"observation rather than claiming a confirmed entry ({trigger})."
        )
    if event_type == "monitored_zone_entry":
        return (
            f"A {class_name}{track_text} transitioned from outside to inside "
            f"the monitored zone '{zone_name}' ({trigger})."
        )
    if event_type == "monitored_zone_presence":
        return (
            f"A {class_name}{track_text} was observed inside the monitored zone "
            f"'{zone_name}' ({trigger})."
        )
    if event_type in {"restricted_zone_loitering", "monitored_zone_loitering"}:
        dwell = _safe_float(event.get("dwell_time_seconds"))
        duration_text = f" for {dwell:.2f} seconds" if dwell is not None else " for a prolonged period"
        return (
            f"A tracked {class_name}{track_text} remained inside the {zone_type} "
            f"zone '{zone_name}'{duration_text}, meeting the configured loitering "
            f"rule ({trigger})."
        )
    if event_type == "unusual_vehicle_stop":
        dwell = _safe_float(event.get("dwell_time_seconds"))
        duration_text = f" for {dwell:.2f} seconds" if dwell is not None else " for the configured stop duration"
        registration = str(event.get("registration_number") or "").strip()
        plate_text = f" Registration observed: {registration}." if registration else " No readable registration was attached to this event."
        return (
            f"A {class_name}{track_text} met the stationary-vehicle rule{duration_text} "
            f"in zone '{zone_name}' ({trigger}).{plate_text}"
        )
    if event_type == "crowd_buildup":
        count = event.get("person_count", "unknown")
        threshold = event.get("minimum_people_threshold", "unknown")
        sustained = _safe_float(event.get("sustained_for_seconds"))
        sustained_text = f" for {sustained:.2f} seconds" if sustained is not None else " for the configured sustain period"
        return (
            f"The zone '{zone_name}' contained {count} tracked people, meeting or "
            f"exceeding its minimum threshold of {threshold}{sustained_text}. "
            "The CrowdAnalyzer emitted a crowd_buildup event."
        )

    reason = event.get("cause") or event.get("trigger_reason") or "the source detector emitted this event"
    return f"The source detector generated '{event_type}' for {class_name}{track_text}: {reason}."


class AlertManager:
    """Create detailed alerts from frame events and video-level anomaly reports.

    Parameters
    ----------
    output_json_path:
        Final JSON file containing one current record per alert.
    output_jsonl_path:
        Optional JSONL export containing one current record per alert.
    evidence_dir:
        Optional directory for the exact event-frame JPEG snapshots.
    deduplication_window_seconds:
        Repeated events with the same camera/zone/type/subject key inside this
        interval are grouped into one alert. Their individual event details and
        snapshots remain in that alert's ``occurrences`` list.
    print_alerts:
        Print the complete alert JSON when a new alert is created.
    """

    def __init__(
        self,
        output_json_path: str | Path,
        output_jsonl_path: str | Path | None = None,
        evidence_dir: str | Path | None = None,
        deduplication_window_seconds: float = 120.0,
        print_alerts: bool = True,
        auto_save: bool = True,
    ) -> None:
        if deduplication_window_seconds < 0:
            raise ValueError("deduplication_window_seconds cannot be negative")

        self.output_json_path = Path(output_json_path)
        self.output_jsonl_path = (
            Path(output_jsonl_path) if output_jsonl_path is not None else None
        )
        self.evidence_dir = Path(evidence_dir) if evidence_dir is not None else None
        self.deduplication_window_seconds = float(deduplication_window_seconds)
        self.print_alerts = bool(print_alerts)
        self.auto_save = bool(auto_save)
        self.alerts: list[dict[str, Any]] = []
        self._active_by_key: dict[tuple[Any, ...], dict[str, Any]] = {}
        self._event_ids_seen: set[str] = set()

    @staticmethod
    def _event_key(event: dict[str, Any], context: dict[str, Any]) -> tuple[Any, ...]:
        camera_id = event.get("camera_id") or context.get("camera_id") or "unknown_camera"
        event_type = event.get("event_type") or "unknown_event"
        zone_id = event.get("zone_id") or "no_zone"
        track_id = event.get("track_id")
        registration = str(event.get("registration_number") or "").strip().upper()

        if event_type == "crowd_buildup":
            subject_key: Any = "aggregate_crowd"
        elif track_id is not None:
            subject_key = f"track:{track_id}"
        elif registration:
            subject_key = f"plate:{registration}"
        else:
            point = event.get("point_xy") or []
            if len(point) == 2:
                # Coarse image cell avoids merging unrelated untracked detections
                # at opposite ends of the same zone.
                subject_key = (
                    f"{event.get('class_name', 'object')}:{event.get('source_model', 'unknown')}:"
                    f"{int(float(point[0]) // 100)}:{int(float(point[1]) // 100)}"
                )
            else:
                subject_key = f"{event.get('class_name', 'object')}:{event.get('source_model', 'unknown')}"

        return (camera_id, zone_id, event_type, subject_key)

    @staticmethod
    def _find_detection(event: dict[str, Any], context: dict[str, Any]) -> dict[str, Any] | None:
        track_id = event.get("track_id")
        class_name = str(event.get("class_name") or "")
        source_model = str(event.get("source_model") or "")
        objects = context.get("objects") or []
        plates = context.get("plates") or []
        faces = context.get("faces") or []

        if track_id is not None:
            if source_model == "license_plate" or class_name == "license_plate":
                for plate in plates:
                    if plate.get("vehicle_track_id") is not None and int(plate["vehicle_track_id"]) == int(track_id):
                        return plate
            for item in objects:
                if item.get("track_id") is not None and int(item["track_id"]) == int(track_id):
                    if not class_name or item.get("class_name") == class_name:
                        return item
            for plate in plates:
                if plate.get("vehicle_track_id") is not None and int(plate["vehicle_track_id"]) == int(track_id):
                    return plate

        # Face observations are frame-level (not ByteTrack identities). Match
        # the closest face box to the event's image point when available.
        if class_name == "face" and faces and event.get("point_xy"):
            px, py = map(float, event["point_xy"])
            candidates = []
            for face in faces:
                bbox = face.get("bbox_xyxy")
                if not bbox or len(bbox) != 4:
                    continue
                x1, y1, x2, y2 = map(float, bbox)
                cx, cy = (x1 + x2) / 2.0, (y1 + y2) / 2.0
                candidates.append((abs(cx - px) + abs(cy - py), face))
            if candidates:
                return min(candidates, key=lambda pair: pair[0])[1]

        return None

    def _save_snapshot(self, frame: Any, alert_id: str, event_id: str, frame_index: int | None) -> str | None:
        if frame is None or self.evidence_dir is None:
            return None
        try:
            import cv2

            self.evidence_dir.mkdir(parents=True, exist_ok=True)
            safe_alert = re.sub(r"[^A-Za-z0-9_-]", "_", alert_id)
            safe_event = re.sub(r"[^A-Za-z0-9_-]", "_", event_id)
            frame_part = str(frame_index) if frame_index is not None else "unknown_frame"
            snapshot_path = self.evidence_dir / f"{safe_alert}_{safe_event}_frame_{frame_part}.jpg"
            if not cv2.imwrite(str(snapshot_path), frame):
                return None
            return str(snapshot_path)
        except Exception as exc:  # evidence failure must not discard the alert
            print(f"WARNING: Could not save alert snapshot: {exc}")
            return None

    def _build_occurrence(
        self,
        event: dict[str, Any],
        context: dict[str, Any],
        alert_id: str,
    ) -> dict[str, Any]:
        fps = _safe_float(context.get("fps"))
        timestamp_sec = _safe_float(event.get("timestamp_sec"))
        if timestamp_sec is None:
            timestamp_sec = _safe_float(context.get("timestamp_sec"))

        frame_index = _safe_int(event.get("frame_index"))
        if frame_index is None:
            frame_index = _safe_int(context.get("frame_index"))
        if timestamp_sec is None and frame_index is not None and fps and fps > 0:
            timestamp_sec = frame_index / fps

        frame_number = frame_index + 1 if frame_index is not None else None
        start_duration = _safe_float(
            event.get("sustained_for_seconds", event.get("dwell_time_seconds"))
        )
        time_window = None
        if timestamp_sec is not None and start_duration is not None and start_duration > 0:
            start_sec = max(0.0, timestamp_sec - start_duration)
            start_frame = int(round(start_sec * fps)) if fps and fps > 0 else None
            time_window = {
                "start_seconds_estimated": round(start_sec, 4),
                "start_timecode_estimated": _timecode(start_sec),
                "start_frame_index_estimated": start_frame,
                "end_seconds": round(timestamp_sec, 4),
                "end_timecode": _timecode(timestamp_sec),
                "end_frame_index": frame_index,
                "duration_seconds_reported_by_detector": round(start_duration, 4),
                "start_is_estimated": True,
                "end_is_event_frame": True,
                "estimation_note": (
                    "The detector reports dwell/sustain duration but does not include "
                    "the original start frame. The start frame/time is therefore estimated."
                ),
            }

        detection = self._find_detection(event, context)
        point_xy = event.get("point_xy")
        bbox = detection.get("bbox_xyxy") if detection else None
        if bbox is None and event.get("bbox_xyxy") is not None:
            bbox = event.get("bbox_xyxy")

        # Crowd events are aggregate events; preserve the individual tracked
        # people and their boxes where those tracks are present in this frame.
        crowd_subjects: list[dict[str, Any]] = []
        if event.get("event_type") == "crowd_buildup":
            wanted_ids = {int(value) for value in event.get("person_track_ids", [])}
            for obj in context.get("objects") or []:
                object_track_id = obj.get("track_id")
                if object_track_id is not None and int(object_track_id) in wanted_ids:
                    crowd_subjects.append({
                        "track_id": int(object_track_id),
                        "class_name": obj.get("class_name"),
                        "confidence": obj.get("confidence"),
                        "bbox_xyxy": obj.get("bbox_xyxy"),
                        "footpoint": obj.get("footpoint"),
                    })

        event_id = str(event.get("event_id") or uuid.uuid4())
        snapshot_path = self._save_snapshot(
            context.get("frame_bgr"), alert_id, event_id, frame_index
        )

        camera = context.get("camera") or {}
        video_path = context.get("video_path") or context.get("video")
        duration_seconds = None
        total_frames = _safe_int(context.get("total_frames"))
        if total_frames is not None and fps and fps > 0:
            duration_seconds = total_frames / fps

        occurrence = {
            "event_id": event_id,
            "event_type": event.get("event_type"),
            "cause": _cause_explanation(event),
            "trigger_reason": event.get("trigger_reason"),
            "priority": _normalise_priority(event.get("severity")),
            "occurred_at_video": {
                "timestamp_seconds": round(timestamp_sec, 4) if timestamp_sec is not None else None,
                "timecode": _timecode(timestamp_sec),
                "frame_index_zero_based": frame_index,
                "frame_number_one_based": frame_number,
                "frame_is_exact": frame_index is not None,
                "time_is_from_video_timeline": timestamp_sec is not None,
                "timeline_note": (
                    "This is elapsed time within the source video, not an absolute "
                    "camera wall-clock timestamp. The current pipeline does not "
                    "provide the camera capture date/time metadata."
                ),
            },
            "time_window": time_window,
            "subject": {
                "class_name": event.get("class_name"),
                "global_class_id": event.get("global_class_id"),
                "source_model": event.get("source_model"),
                "track_id": event.get("track_id"),
                "tracking_mode": event.get("tracking_mode"),
                "detection_confidence": (
                    event.get("detection_confidence")
                    if event.get("detection_confidence") is not None
                    else (detection.get("confidence") if detection else None)
                ),
                "bbox_xyxy": bbox,
                "point_xy": point_xy,
                "registration_number": event.get("registration_number") or (detection or {}).get("registration_number", ""),
                "ocr_confidence": event.get("ocr_confidence") if event.get("ocr_confidence") is not None else (detection or {}).get("ocr_confidence"),
                "associated_detection_found_in_current_frame": detection is not None,
            },
            "crowd_details": {
                "person_count": event.get("person_count"),
                "minimum_people_threshold": event.get("minimum_people_threshold"),
                "sustained_for_seconds": event.get("sustained_for_seconds"),
                "relative_density_people_per_normalized_frame_area": event.get("relative_density_people_per_normalized_frame_area"),
                "person_track_ids": event.get("person_track_ids", []),
                "tracked_person_details_in_event_frame": crowd_subjects,
            } if event.get("event_type") == "crowd_buildup" else None,
            "camera": {
                "camera_id": event.get("camera_id") or context.get("camera_id") or camera.get("camera_id"),
                "camera_name": camera.get("name") or context.get("camera_name"),
                "location": camera.get("location") or context.get("camera_location"),
                "description": camera.get("description"),
            },
            "zone": {
                "zone_id": event.get("zone_id"),
                "zone_name": event.get("zone_name"),
                "zone_type": event.get("zone_type"),
                "zone_config_version": event.get("zone_config_version"),
            },
            "video": {
                "path": str(video_path) if video_path else None,
                "filename": Path(str(video_path)).name if video_path else None,
                "fps": fps,
                "total_frames": total_frames,
                "duration_seconds": round(duration_seconds, 4) if duration_seconds is not None else None,
                "frame_width": context.get("frame_width"),
                "frame_height": context.get("frame_height"),
                "video_stride": context.get("video_stride"),
            },
            "evidence": {
                "event_frame_snapshot": snapshot_path,
                "source_video_path": str(video_path) if video_path else None,
                "snapshot_saved": snapshot_path is not None,
            },
            # Retain every detector-provided field without discarding any detail.
            "source_event": _json_safe(event),
            "created_at_utc": _utc_now(),
        }
        return _json_safe(occurrence)

    def _new_alert(self, occurrence: dict[str, Any], event: dict[str, Any], key: tuple[Any, ...]) -> dict[str, Any]:
        priority = occurrence["priority"]
        title = _EVENT_TITLES.get(str(event.get("event_type")), str(event.get("event_type", "Security Event")).replace("_", " ").title())
        occurred = occurrence["occurred_at_video"]
        alert = {
            "alert_id": str(uuid.uuid4()),
            "alert_title": title,
            "alert_type": event.get("event_type"),
            "priority": priority,
            "status": "NEW",
            "human_review_required": True,
            "confirmed_as_crime": False,
            "cause": occurrence["cause"],
            "why_this_alert_was_generated": {
                "explanation": occurrence["cause"],
                "detector_trigger_reason": event.get("trigger_reason"),
                "source_rule_fields": _json_safe(event),
            },
            "camera": occurrence["camera"],
            "zone": occurrence["zone"],
            "video": occurrence["video"],
            "first_occurrence_video_time": occurred,
            "last_occurrence_video_time": occurred,
            "occurrence_count": 1,
            "related_event_ids": [occurrence["event_id"]],
            "occurrences": [occurrence],
            "status_history": [{"status": "NEW", "changed_at_utc": _utc_now(), "changed_by": "system"}],
            "created_at_utc": _utc_now(),
            "updated_at_utc": _utc_now(),
            "_deduplication_key": list(key),
        }
        return alert

    def ingest_frame_events(self, events: list[dict[str, Any]], context: dict[str, Any]) -> list[dict[str, Any]]:
        """Ingest the current frame's newly emitted events and print new alerts."""
        changed_alerts: list[dict[str, Any]] = []
        for event in events or []:
            if not isinstance(event, dict):
                continue
            event_type = str(event.get("event_type") or "")
            # Exits remain in event history, but do not open a fresh alert.
            if event_type.endswith("_exit"):
                continue

            event_id = str(event.get("event_id") or "")
            if event_id and event_id in self._event_ids_seen:
                continue
            if event_id:
                self._event_ids_seen.add(event_id)

            key = self._event_key(event, context)
            event_time = _safe_float(event.get("timestamp_sec"))
            if event_time is None:
                event_time = _safe_float(context.get("timestamp_sec"))

            existing = self._active_by_key.get(key)
            can_group = False
            if existing and existing.get("status") in _ACTIVE_STATUSES:
                last_time = _safe_float(existing.get("_last_event_timestamp_sec"))
                if event_time is not None and last_time is not None:
                    can_group = 0 <= event_time - last_time <= self.deduplication_window_seconds
                else:
                    can_group = True

            if can_group:
                occurrence = self._build_occurrence(event, context, existing["alert_id"])
                existing["occurrences"].append(occurrence)
                existing["occurrence_count"] = len(existing["occurrences"])
                existing["related_event_ids"].append(occurrence["event_id"])
                existing["last_occurrence_video_time"] = occurrence["occurred_at_video"]
                existing["updated_at_utc"] = _utc_now()
                previous_priority = existing["priority"]
                new_priority = occurrence["priority"]
                if _PRIORITY_RANK[new_priority] > _PRIORITY_RANK.get(previous_priority, 0):
                    existing["priority"] = new_priority
                existing["cause"] = occurrence["cause"]
                existing["why_this_alert_was_generated"]["latest_explanation"] = occurrence["cause"]
                if event_time is not None:
                    existing["_last_event_timestamp_sec"] = event_time
                changed_alerts.append(existing)
                if self.auto_save:
                    self.save()
                print(
                    f"[ALERT UPDATED] {existing['alert_id']} | "
                    f"{existing['alert_title']} | occurrences={existing['occurrence_count']}"
                )
                continue

            alert_id = str(uuid.uuid4())
            occurrence = self._build_occurrence(event, context, alert_id)
            alert = self._new_alert(occurrence, event, key)
            if event_time is not None:
                alert["_last_event_timestamp_sec"] = event_time
            self.alerts.append(alert)
            self._active_by_key[key] = alert
            changed_alerts.append(alert)
            if self.auto_save:
                self.save()
            if self.print_alerts:
                self.print_alert(alert)

        return changed_alerts

    def ingest_anomaly_report(self, report: dict[str, Any] | None, context: dict[str, Any]) -> dict[str, Any] | None:
        """Create a video-level review alert from the actual two-stage report.

        The current VideoMAE implementation predicts over the full clip and
        returns one clip spanning start_seconds=0 to end_seconds=duration. It
        does not localize the predicted category to a particular frame. This
        method therefore records the full video frame/time range and explicitly
        marks frame-level localization as unavailable.
        """
        if not isinstance(report, dict):
            return None
        binary = report.get("stage_1_binary_classification") or {}
        prediction = str(binary.get("prediction") or "").upper()
        if prediction != "SUSPICIOUS":
            return None

        stage2 = report.get("stage_2_videomae_classification") or {}
        final_category = stage2.get("final_category")
        final_confidence = _safe_float(stage2.get("final_confidence"))
        category_is_normal = str(final_category or "").casefold() == "normalvideos" or str(final_category or "").casefold() == "normal"
        event_type = "anomaly_classification_disagreement" if category_is_normal else "video_suspicious_activity"
        priority = "MEDIUM" if category_is_normal else "HIGH"

        fps = _safe_float(binary.get("source_fps")) or _safe_float(context.get("fps"))
        total_frames = _safe_int(binary.get("source_total_frames")) or _safe_int(context.get("total_frames"))
        duration = _safe_float(stage2.get("clip_duration_seconds"))
        if duration is None and fps and fps > 0 and total_frames is not None:
            duration = total_frames / fps
        last_frame = total_frames - 1 if total_frames is not None and total_frames > 0 else None
        top_probabilities = stage2.get("average_class_probabilities") or {}
        sorted_probabilities = sorted(
            ((str(label), _safe_float(score)) for label, score in top_probabilities.items()),
            key=lambda pair: pair[1] if pair[1] is not None else -1.0,
            reverse=True,
        )
        binary_score = _safe_float(binary.get("suspicious_score"))
        threshold = _safe_float(binary.get("threshold"))

        if category_is_normal:
            cause = (
                f"The binary classifier flagged the video as SUSPICIOUS "
                f"(suspicious score={binary_score:.4f}, threshold={threshold:.4f}) but "
                "the 14-class VideoMAE classifier selected NormalVideos. This is a "
                "classifier disagreement and is sent for human review, not treated as a confirmed crime."
                if binary_score is not None and threshold is not None
                else "The binary classifier flagged the video as SUSPICIOUS, but VideoMAE selected NormalVideos. Human review is required; this is not a confirmed crime."
            )
        else:
            category_text = str(final_category or "an unspecified category")
            confidence_text = f" with confidence {final_confidence:.4f}" if final_confidence is not None else ""
            if binary_score is not None and threshold is not None:
                cause = (
                    f"The binary classifier flagged the video as SUSPICIOUS because its "
                    f"suspicious score ({binary_score:.4f}) met/exceeded its decision "
                    f"threshold ({threshold:.4f}). The 14-class VideoMAE classifier then "
                    f"classified the full video as '{category_text}'{confidence_text}. "
                    "This is a model prediction requiring human verification, not a confirmed crime."
                )
            else:
                cause = (
                    f"The two-stage anomaly pipeline flagged this video as SUSPICIOUS and "
                    f"VideoMAE classified it as '{category_text}'{confidence_text}. "
                    "This is a model prediction requiring human verification, not a confirmed crime."
                )

        video_path = report.get("video") or context.get("video_path")
        camera = context.get("camera") or {}
        alert_id = str(uuid.uuid4())
        anomaly_event_id = str(uuid.uuid4())
        created_at = _utc_now()
        occurrence = {
            "event_id": anomaly_event_id,
            "event_type": event_type,
            "cause": cause,
            "trigger_reason": "two_stage_video_classifier_flagged_suspicious",
            "priority": priority,
            "occurred_at_video": {
                "start_seconds": 0.0,
                "start_timecode": _timecode(0.0),
                "end_seconds": duration,
                "end_timecode": _timecode(duration),
                "first_frame_index_zero_based": 0 if total_frames else None,
                "last_frame_index_zero_based": last_frame,
                "total_frames": total_frames,
                "frame_localization_available": False,
                "localization_note": (
                    "The supplied two-stage classifier report contains a full-video/clip prediction, "
                    "not a crime-specific frame index. The frame range identifies the analyzed video "
                    "interval only; it does not claim the event occurred on every frame."
                ),
            },
            "camera": {
                "camera_id": context.get("camera_id") or camera.get("camera_id"),
                "camera_name": camera.get("name") or context.get("camera_name"),
                "location": camera.get("location") or context.get("camera_location"),
                "description": camera.get("description"),
            },
            "video": {
                "path": str(video_path) if video_path else None,
                "filename": Path(str(video_path)).name if video_path else None,
                "fps": fps,
                "total_frames": total_frames,
                "duration_seconds": duration,
                "frame_width": context.get("frame_width"),
                "frame_height": context.get("frame_height"),
            },
            "classification_details": {
                "pipeline": report.get("pipeline"),
                "processed_at_utc": report.get("processed_at_utc"),
                "stage_1_binary_classification": binary,
                "stage_2_status": report.get("stage_2_status"),
                "stage_2_videomae_classification": stage2,
                "top_class_probabilities": sorted_probabilities[:5],
            },
            "human_review_required": True,
            "source_report": _json_safe(report),
            "created_at_utc": created_at,
        }
        alert = {
            "alert_id": alert_id,
            "alert_title": _EVENT_TITLES[event_type],
            "alert_type": event_type,
            "priority": priority,
            "status": "NEW",
            "human_review_required": True,
            "confirmed_as_crime": False,
            "cause": cause,
            "why_this_alert_was_generated": {
                "explanation": cause,
                "detector_trigger_reason": "two_stage_video_classifier_flagged_suspicious",
                "source_rule_fields": _json_safe({
                    "binary_prediction": prediction,
                    "suspicious_score": binary_score,
                    "binary_threshold": threshold,
                    "stage_2_category": final_category,
                    "stage_2_confidence": final_confidence,
                }),
            },
            "camera": occurrence["camera"],
            "zone": None,
            "video": occurrence["video"],
            "first_occurrence_video_time": occurrence["occurred_at_video"],
            "last_occurrence_video_time": occurrence["occurred_at_video"],
            "occurrence_count": 1,
            "related_event_ids": [anomaly_event_id],
            "occurrences": [occurrence],
            "status_history": [{"status": "NEW", "changed_at_utc": created_at, "changed_by": "system"}],
            "created_at_utc": created_at,
            "updated_at_utc": created_at,
            "_deduplication_key": ["video", str(video_path), event_type],
        }

        # Video-level classifier runs once for a video. This in-memory key
        # prevents accidental duplicate submission within the same manager.
        key = ("video", str(video_path), event_type)
        existing = self._active_by_key.get(key)
        if existing and existing.get("status") in _ACTIVE_STATUSES:
            existing["occurrences"].append(occurrence)
            existing["occurrence_count"] = len(existing["occurrences"])
            existing["related_event_ids"].append(anomaly_event_id)
            existing["updated_at_utc"] = _utc_now()
            alert = existing
        else:
            self.alerts.append(alert)
            self._active_by_key[key] = alert
            if self.auto_save:
                self.save()
            if self.print_alerts:
                self.print_alert(alert)
        return alert

    def update_status(self, alert_id: str, new_status: str, changed_by: str, reason: str = "") -> dict[str, Any]:
        """Update the manual-review lifecycle for an alert."""
        new_status = str(new_status).strip().upper()
        allowed = {"NEW", "ACKNOWLEDGED", "INVESTIGATING", "RESOLVED", "DISMISSED"}
        if new_status not in allowed:
            raise ValueError(f"new_status must be one of {sorted(allowed)}")
        for alert in self.alerts:
            if alert["alert_id"] == alert_id:
                alert["status"] = new_status
                alert["updated_at_utc"] = _utc_now()
                alert["status_history"].append({
                    "status": new_status,
                    "changed_at_utc": _utc_now(),
                    "changed_by": str(changed_by),
                    "reason": str(reason),
                })
                if self.auto_save:
                    self.save()
                return alert
        raise KeyError(f"Alert not found: {alert_id}")

    def print_alert(self, alert: dict[str, Any]) -> None:
        printable_alert = {
            key: value for key, value in alert.items()
            if not key.startswith("_")
        }
        print("\n" + "=" * 88)
        print("BORDER SURVEILLANCE ALERT")
        print("=" * 88)
        print(json.dumps(_json_safe(printable_alert), indent=4, ensure_ascii=False))
        print("=" * 88 + "\n")

    def save(self) -> tuple[Path, Path | None]:
        """Write the current alert collection to JSON and optional JSONL files."""
        self.output_json_path.parent.mkdir(parents=True, exist_ok=True)
        export_alerts = []
        for alert in self.alerts:
            clean_alert = {key: value for key, value in alert.items() if not key.startswith("_")}
            export_alerts.append(_json_safe(clean_alert))

        with self.output_json_path.open("w", encoding="utf-8") as file:
            json.dump(export_alerts, file, indent=4, ensure_ascii=False)
            file.write("\n")

        if self.output_jsonl_path is not None:
            self.output_jsonl_path.parent.mkdir(parents=True, exist_ok=True)
            with self.output_jsonl_path.open("w", encoding="utf-8") as file:
                for alert in export_alerts:
                    file.write(json.dumps(alert, ensure_ascii=False) + "\n")

        return self.output_json_path, self.output_jsonl_path
