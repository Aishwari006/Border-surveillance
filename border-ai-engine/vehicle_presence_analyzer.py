"""Per-zone vehicle occupancy, dwell and ANPR context reporting.

This module intentionally produces presence snapshots, not duplicate entry or
stationary-stop events. IntrusionDetector owns zone entry/exit events, while
LoiteringDetector owns unusual_vehicle_stop events.
"""
from __future__ import annotations

import math
from typing import Any

import cv2
import numpy as np


VEHICLE_CLASS_IDS = {2, 3, 5, 7}
VEHICLE_CLASS_NAMES = {"car", "motorcycle", "bus", "truck"}


def _monitored_ids(zone: dict[str, Any]) -> set[int]:
    if "monitored_global_class_ids" in zone:
        return {int(value) for value in zone.get("monitored_global_class_ids", [])}
    records = zone.get("monitored_classes", [])
    if records and isinstance(records[0], dict):
        return {int(item["global_class_id"]) for item in records}
    return set(VEHICLE_CLASS_IDS)


def _point(obj: dict[str, Any]) -> tuple[float, float]:
    footpoint = obj.get("footpoint")
    if footpoint is not None:
        return float(footpoint[0]), float(footpoint[1])
    x1, y1, x2, y2 = map(float, obj["bbox_xyxy"])
    return (x1 + x2) / 2.0, y2


def _polygon(zone: dict[str, Any], width: int, height: int) -> np.ndarray:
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


class VehiclePresenceAnalyzer:
    """Report tracked vehicle occupancy and attached OCR/motion context per zone."""

    def __init__(
        self,
        camera_id: str,
        zones: list[dict[str, Any]],
        max_track_missing_seconds: float = 2.0,
        stationary_speed_threshold_px_per_sec: float = 5.0,
        stationary_duration_threshold_seconds: float = 30.0,
    ) -> None:
        if max_track_missing_seconds < 0:
            raise ValueError("max_track_missing_seconds cannot be negative")
        if stationary_speed_threshold_px_per_sec < 0:
            raise ValueError("stationary speed threshold cannot be negative")
        if stationary_duration_threshold_seconds < 0:
            raise ValueError("stationary duration threshold cannot be negative")

        self.camera_id = str(camera_id)
        self.zones = [zone for zone in zones if zone.get("enabled", True)]
        self.max_track_missing_seconds = float(max_track_missing_seconds)
        self.stationary_speed_threshold = float(stationary_speed_threshold_px_per_sec)
        self.stationary_duration_threshold = float(stationary_duration_threshold_seconds)
        # (zone_id, class_name, track_id) -> first/last seen and plate metadata
        self._states: dict[tuple[str, str, int], dict[str, Any]] = {}
        self._unique_tracks: dict[str, set[tuple[str, int]]] = {}
        self._max_counts: dict[str, int] = {}

    def update(
        self,
        *,
        timestamp_sec: float,
        frame_shape: tuple[int, ...],
        objects: list[dict[str, Any]],
        plates: list[dict[str, Any]] | None = None,
        motion_features: dict[str, dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        if len(frame_shape) < 2:
            raise ValueError("frame_shape must contain height and width")
        height, width = int(frame_shape[0]), int(frame_shape[1])
        if height <= 0 or width <= 0:
            raise ValueError("frame dimensions must be positive")
        timestamp = float(timestamp_sec)
        if not math.isfinite(timestamp) or timestamp < 0:
            raise ValueError("timestamp_sec must be finite and non-negative")

        motion_features = motion_features or {}
        plates_by_vehicle: dict[int, list[dict[str, Any]]] = {}
        for plate in plates or []:
            track_id = plate.get("vehicle_track_id")
            if track_id is not None:
                plates_by_vehicle.setdefault(int(track_id), []).append(plate)

        tracked_vehicles: list[dict[str, Any]] = []
        for obj in objects:
            if obj.get("track_id") is None:
                continue
            class_id = int(obj.get("global_class_id", -1))
            class_name = str(obj.get("class_name", ""))
            if class_id not in VEHICLE_CLASS_IDS or class_name not in VEHICLE_CLASS_NAMES:
                continue
            tracked_vehicles.append(obj)

        # Vehicle IDs observed in this frame help expire states for tracks that
        # are present but have physically left a polygon.
        present_track_ids = {
            (str(obj["class_name"]), int(obj["track_id"])) for obj in tracked_vehicles
        }
        summaries: list[dict[str, Any]] = []

        for zone in self.zones:
            zone_id = str(zone["zone_id"])
            monitored = _monitored_ids(zone)
            allowed_vehicle_ids = monitored.intersection(VEHICLE_CLASS_IDS)
            plates_only_selection = 80 in monitored
            if not allowed_vehicle_ids and not plates_only_selection:
                continue

            polygon = _polygon(zone, width, height)
            zone_vehicles: list[dict[str, Any]] = []
            observed_state_keys: set[tuple[str, str, int]] = set()

            for obj in tracked_vehicles:
                class_id = int(obj["global_class_id"])
                track_id = int(obj["track_id"])
                if class_id not in allowed_vehicle_ids:
                    # If a zone selects only class 80 (license_plate), count a
                    # vehicle only when this frame has a plate associated to it.
                    if not plates_only_selection or track_id not in plates_by_vehicle:
                        continue
                point = _point(obj)
                inside = cv2.pointPolygonTest(polygon, point, False) >= 0
                class_name = str(obj["class_name"])
                state_key = (zone_id, class_name, track_id)

                if not inside:
                    self._states.pop(state_key, None)
                    continue

                state = self._states.get(state_key)
                if state is None or timestamp - float(state["last_seen_sec"]) > self.max_track_missing_seconds:
                    state = {
                        "first_seen_sec": timestamp,
                        "last_seen_sec": timestamp,
                        "registration_number": "",
                        "ocr_confidence": 0.0,
                    }
                    self._states[state_key] = state
                state["last_seen_sec"] = timestamp
                observed_state_keys.add(state_key)

                plate_candidates = plates_by_vehicle.get(track_id, [])
                if plate_candidates:
                    best_plate = max(
                        plate_candidates,
                        key=lambda item: float(item.get("ocr_confidence", 0.0)),
                    )
                    candidate_conf = float(best_plate.get("ocr_confidence", 0.0))
                    if candidate_conf >= float(state["ocr_confidence"]):
                        state["registration_number"] = str(
                            best_plate.get("registration_number", "")
                        )
                        state["ocr_confidence"] = candidate_conf

                feature_key = f"{class_name}:{track_id}"
                features = motion_features.get(feature_key, {})
                speed = float(features.get("instantaneous_speed_px_per_sec", 0.0))
                stationary_duration = float(features.get("stationary_duration_sec", 0.0))
                is_stationary = (
                    stationary_duration >= self.stationary_duration_threshold
                    and speed <= self.stationary_speed_threshold
                )

                zone_vehicles.append({
                    "class_name": class_name,
                    "global_class_id": class_id,
                    "track_id": track_id,
                    "point_xy": [round(point[0], 2), round(point[1], 2)],
                    "first_seen_sec": round(float(state["first_seen_sec"]), 4),
                    "last_seen_sec": round(timestamp, 4),
                    "zone_dwell_seconds": round(max(0.0, timestamp - float(state["first_seen_sec"])), 3),
                    "speed_px_per_sec": round(speed, 3),
                    "stationary_duration_seconds": round(stationary_duration, 3),
                    "is_stationary": bool(is_stationary),
                    "registration_number": state["registration_number"],
                    "ocr_confidence": round(float(state["ocr_confidence"]), 4),
                    "tracking_mode": "bytetrack",
                })

            # Clear a zone state if the vehicle is still being tracked but no
            # longer appears inside the zone. Keep a briefly missed state for a
            # small grace interval to avoid flickering occupancy.
            for key in list(self._states):
                if key[0] != zone_id or key in observed_state_keys:
                    continue
                class_name, track_id = key[1], key[2]
                if (class_name, track_id) in present_track_ids:
                    self._states.pop(key, None)

            class_counts: dict[str, int] = {}
            for vehicle in zone_vehicles:
                class_counts[vehicle["class_name"]] = class_counts.get(vehicle["class_name"], 0) + 1

            count = len(zone_vehicles)
            self._max_counts[zone_id] = max(self._max_counts.get(zone_id, 0), count)
            self._unique_tracks.setdefault(zone_id, set()).update(
                (vehicle["class_name"], vehicle["track_id"])
                for vehicle in zone_vehicles
            )
            summaries.append({
                "camera_id": self.camera_id,
                "zone_id": zone_id,
                "zone_name": zone.get("name", zone_id),
                "zone_type": zone.get("zone_type", "monitored"),
                "timestamp_sec": round(timestamp, 4),
                "vehicle_count": count,
                "vehicle_class_counts": class_counts,
                "vehicles": sorted(zone_vehicles, key=lambda item: (item["class_name"], item["track_id"])),
                "occupied": count > 0,
            })

        # Drop state after a track has been missing for longer than the grace.
        expired = [
            key for key, state in self._states.items()
            if timestamp - float(state["last_seen_sec"]) > self.max_track_missing_seconds
        ]
        for key in expired:
            self._states.pop(key, None)

        return {"zones": summaries}

    def reset(self) -> None:
        self._states.clear()
        self._unique_tracks.clear()
        self._max_counts.clear()

    def get_statistics(self) -> dict[str, Any]:
        return {
            "unique_vehicle_tracks_by_zone": {
                zone_id: len(tracks) for zone_id, tracks in self._unique_tracks.items()
            },
            "maximum_simultaneous_vehicles_by_zone": dict(self._max_counts),
            "active_zone_vehicle_states": len(self._states),
        }
