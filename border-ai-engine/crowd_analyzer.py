"""Zone-based crowd counts and sustained crowd-buildup events.

Counts unique, tracked COCO person IDs inside each configured polygon. Density
is deliberately reported as a relative image-area proxy, not persons per m².
"""
from __future__ import annotations

import math
import uuid
from typing import Any

import cv2
import numpy as np


def _monitored_ids(zone: dict[str, Any]) -> set[int]:
    if "monitored_global_class_ids" in zone:
        return {int(value) for value in zone.get("monitored_global_class_ids", [])}
    records = zone.get("monitored_classes", [])
    if records and isinstance(records[0], dict):
        return {int(item["global_class_id"]) for item in records}
    # Older or incomplete zone config: person is the default crowd class.
    return {0}


def _footpoint(obj: dict[str, Any]) -> tuple[float, float]:
    point = obj.get("footpoint")
    if point is not None:
        return float(point[0]), float(point[1])
    x1, y1, x2, y2 = map(float, obj["bbox_xyxy"])
    return (x1 + x2) / 2.0, y2


def _polygon_pixels(zone: dict[str, Any], width: int, height: int) -> np.ndarray:
    points = []
    for x_norm, y_norm in zone["polygon_normalized"]:
        x_norm, y_norm = float(x_norm), float(y_norm)
        if not (0 <= x_norm <= 1 and 0 <= y_norm <= 1):
            raise ValueError(f"Zone {zone['zone_id']} has non-normalized coordinates")
        points.append((
            min(width - 1, max(0, round(x_norm * (width - 1)))),
            min(height - 1, max(0, round(y_norm * (height - 1)))),
        ))
    if len(points) < 3:
        raise ValueError(f"Zone {zone['zone_id']} needs at least three points")
    return np.asarray(points, dtype=np.int32).reshape((-1, 1, 2))


class CrowdAnalyzer:
    """Count people in each camera zone and emit one event per crowd episode."""

    def __init__(
        self,
        camera_id: str,
        zones: list[dict[str, Any]],
        zone_config_version: int,
        default_min_people: int = 5,
        default_sustain_seconds: float = 5.0,
        default_reset_below_count: int | None = None,
    ) -> None:
        if default_min_people < 2:
            raise ValueError("default_min_people must be at least 2")
        if default_sustain_seconds < 0:
            raise ValueError("default_sustain_seconds cannot be negative")
        self.camera_id = str(camera_id)
        self.zones = [zone for zone in zones if zone.get("enabled", True)]
        self.zone_config_version = int(zone_config_version)
        self.default_min_people = int(default_min_people)
        self.default_sustain_seconds = float(default_sustain_seconds)
        self.default_reset_below_count = (
            int(default_reset_below_count)
            if default_reset_below_count is not None
            else self.default_min_people - 1
        )
        self._states: dict[str, dict[str, Any]] = {}
        self._event_counts: dict[str, int] = {}
        self._max_counts: dict[str, int] = {}

    def update(
        self,
        *,
        frame_index: int,
        timestamp_sec: float,
        frame_shape: tuple[int, ...],
        objects: list[dict[str, Any]],
    ) -> dict[str, Any]:
        if len(frame_shape) < 2:
            raise ValueError("frame_shape must contain height and width")
        height, width = int(frame_shape[0]), int(frame_shape[1])
        if height <= 0 or width <= 0:
            raise ValueError("frame dimensions must be positive")
        timestamp = float(timestamp_sec)
        if not math.isfinite(timestamp) or timestamp < 0:
            raise ValueError("timestamp_sec must be finite and non-negative")

        # Only stable person track IDs are counted. A per-frame box without an
        # ID cannot safely be deduplicated across frames.
        persons_by_track: dict[int, dict[str, Any]] = {}
        for obj in objects:
            if int(obj.get("global_class_id", -1)) != 0 or obj.get("class_name") != "person":
                continue
            if obj.get("track_id") is None:
                continue
            track_id = int(obj["track_id"])
            persons_by_track[track_id] = obj

        summaries: list[dict[str, Any]] = []
        events: list[dict[str, Any]] = []
        observed_zone_ids: set[str] = set()

        for zone in self.zones:
            zone_id = str(zone["zone_id"])
            if 0 not in _monitored_ids(zone):
                continue
            observed_zone_ids.add(zone_id)
            polygon = _polygon_pixels(zone, width, height)
            inside: dict[int, dict[str, Any]] = {}

            for track_id, obj in persons_by_track.items():
                point = _footpoint(obj)
                if cv2.pointPolygonTest(polygon, point, False) >= 0:
                    inside[track_id] = obj

            count = len(inside)
            polygon_area_px = abs(float(cv2.contourArea(polygon)))
            frame_area_px = float(width * height)
            area_fraction = polygon_area_px / frame_area_px if frame_area_px else 0.0
            relative_density = count / max(area_fraction, 1e-9) if count else 0.0

            min_people = int(zone.get("crowd_min_people", self.default_min_people))
            sustain = float(zone.get("crowd_sustain_seconds", self.default_sustain_seconds))
            reset_below = int(zone.get(
                "crowd_reset_below_count",
                min(self.default_reset_below_count, min_people - 1),
            ))
            if min_people < 2 or sustain < 0 or reset_below < 0 or reset_below >= min_people:
                raise ValueError(f"Invalid crowd settings in zone {zone_id}")

            state = self._states.setdefault(zone_id, {
                "above_threshold_since_sec": None,
                "event_emitted": False,
                "last_count": 0,
            })

            if count >= min_people:
                if state["above_threshold_since_sec"] is None:
                    state["above_threshold_since_sec"] = timestamp
                sustained = timestamp - float(state["above_threshold_since_sec"])
                if sustained >= sustain and not state["event_emitted"]:
                    severity = "high" if count >= min_people * 2 else "medium"
                    events.append({
                        "event_id": str(uuid.uuid4()),
                        "camera_id": self.camera_id,
                        "zone_config_version": self.zone_config_version,
                        "zone_id": zone_id,
                        "zone_name": zone.get("name", zone_id),
                        "zone_type": zone.get("zone_type", "monitored"),
                        "event_type": "crowd_buildup",
                        "severity": severity,
                        "class_name": "person",
                        "global_class_id": 0,
                        "source_model": "coco",
                        "track_id": None,
                        "tracking_mode": "aggregate_tracks",
                        "point_xy": [
                            round(float(np.mean(polygon[:, 0, 0])), 2),
                            round(float(np.mean(polygon[:, 0, 1])), 2),
                        ],
                        "timestamp_sec": round(timestamp, 4),
                        "frame_index": int(frame_index),
                        "person_count": count,
                        "minimum_people_threshold": min_people,
                        "sustained_for_seconds": round(sustained, 3),
                        "relative_density_people_per_normalized_frame_area": round(relative_density, 4),
                        "person_track_ids": sorted(inside),
                        "review_status": "pending",
                    })
                    state["event_emitted"] = True
            elif count <= reset_below:
                state["above_threshold_since_sec"] = None
                state["event_emitted"] = False

            state["last_count"] = count
            self._max_counts[zone_id] = max(self._max_counts.get(zone_id, 0), count)
            summaries.append({
                "zone_id": zone_id,
                "zone_name": zone.get("name", zone_id),
                "person_count": count,
                "person_track_ids": sorted(inside),
                "zone_area_fraction_of_frame": round(area_fraction, 8),
                "relative_density_people_per_normalized_frame_area": round(relative_density, 4),
                "crowd_min_people": min_people,
                "crowd_sustain_seconds": sustain,
                "crowd_threshold_active": state["above_threshold_since_sec"] is not None,
                "crowd_event_emitted_for_episode": bool(state["event_emitted"]),
            })

        # Drop per-zone episode state only for zones no longer in the active config.
        for zone_id in list(self._states):
            if zone_id not in observed_zone_ids:
                self._states.pop(zone_id, None)

        for event in events:
            name = event["event_type"]
            self._event_counts[name] = self._event_counts.get(name, 0) + 1

        return {"events": events, "zones": summaries}

    def reset(self) -> None:
        self._states.clear()
        self._event_counts.clear()
        self._max_counts.clear()

    def get_statistics(self) -> dict[str, Any]:
        return {
            "total_events": sum(self._event_counts.values()),
            "event_type_counts": dict(self._event_counts),
            "maximum_person_count_by_zone": dict(self._max_counts),
        }
