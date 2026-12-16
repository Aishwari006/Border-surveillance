"""Rule-based loitering and prolonged vehicle-stop detection inside camera zones.

This module uses track IDs, footpoints, camera zones and temporal features. It
is not a neural network. It emits one loitering event per continuous zone stay
and one stationary-vehicle event per qualifying stop.
"""
from __future__ import annotations

import math
import uuid
from typing import Any

import cv2
import numpy as np



VEHICLE_CLASSES = {"car", "motorcycle", "bus", "truck"}


class LoiteringDetector:
    def __init__(
        self,
        camera_id: str,
        zones: list[dict[str, Any]],
        zone_config_version: int,
        default_loitering_threshold_seconds: float = 60.0,
        default_stationary_vehicle_threshold_seconds: float = 30.0,
        stationary_speed_threshold_px_per_sec: float = 5.0,
        max_track_missing_seconds: float = 2.0,
        boundary_hysteresis_px: float = 3.0,
    ) -> None:
        if default_loitering_threshold_seconds <= 0:
            raise ValueError("Loitering threshold must be positive")
        if default_stationary_vehicle_threshold_seconds <= 0:
            raise ValueError("Stationary vehicle threshold must be positive")
        if stationary_speed_threshold_px_per_sec < 0:
            raise ValueError("Stationary speed threshold cannot be negative")
        if max_track_missing_seconds < 0:
            raise ValueError("Missing-track grace cannot be negative")

        self.camera_id = str(camera_id)
        self.zones = [
            zone for zone in zones
            if zone.get("enabled", True)
            and zone.get("zone_type") in {"restricted", "monitored"}
        ]
        self.zone_config_version = int(zone_config_version)
        self.default_loitering_threshold = float(default_loitering_threshold_seconds)
        self.default_stationary_vehicle_threshold = float(
            default_stationary_vehicle_threshold_seconds
        )
        self.stationary_speed_threshold = float(stationary_speed_threshold_px_per_sec)
        self.max_track_missing_seconds = float(max_track_missing_seconds)
        self.boundary_hysteresis_px = max(0.0, float(boundary_hysteresis_px))

        # (zone_id, source_model, class_id, track_key) -> dwell/trigger state
        self._states: dict[tuple[str, str, int, str], dict[str, Any]] = {}
        self._event_counts: dict[str, int] = {}

    @staticmethod
    def _monitored_ids(zone: dict[str, Any]) -> set[int]:
        ids = zone.get("monitored_global_class_ids")
        if ids is not None:
            return {int(value) for value in ids}
        records = zone.get("monitored_classes", [])
        if records and isinstance(records[0], dict):
            return {int(item["global_class_id"]) for item in records}
        return set()

    @staticmethod
    def _object_point(obj: dict[str, Any]) -> tuple[float, float]:
        footpoint = obj.get("footpoint")
        if footpoint is not None:
            return float(footpoint[0]), float(footpoint[1])
        x1, y1, x2, y2 = map(float, obj["bbox_xyxy"])
        return (x1 + x2) / 2.0, y2

    @staticmethod
    def _make_event(
        camera_id: str,
        zone: dict[str, Any],
        observation: dict[str, Any],
        event_type: str,
        severity: str,
        timestamp_sec: float,
        frame_index: int,
        dwell_seconds: float,
        trigger_reason: str,
    ) -> dict[str, Any]:
        return {
            "event_id": str(uuid.uuid4()),
            "camera_id": camera_id,
            "zone_config_version": observation.get("zone_config_version"),
            "zone_id": zone["zone_id"],
            "zone_name": zone.get("name", zone["zone_id"]),
            "zone_type": zone.get("zone_type", "monitored"),
            "event_type": event_type,
            "severity": severity,
            "trigger_reason": trigger_reason,
            "class_name": observation["class_name"],
            "global_class_id": int(observation["global_class_id"]),
            "source_model": observation.get("source_model", "coco"),
            "track_id": int(observation["track_id"]),
            "tracking_mode": observation.get("tracking_mode", "bytetrack"),
            "timestamp_sec": round(float(timestamp_sec), 4),
            "frame_index": int(frame_index),
            "point_xy": [
                round(float(observation["point"][0]), 2),
                round(float(observation["point"][1]), 2),
            ],
            "dwell_time_seconds": round(float(dwell_seconds), 3),
            "registration_number": observation.get("registration_number", ""),
            "ocr_confidence": float(observation.get("ocr_confidence", 0.0)),
            "review_status": "pending",
        }

    def _build_observations(
        self,
        objects: list[dict[str, Any]],
        plates: list[dict[str, Any]],
        zone_config_version: int,
    ) -> list[dict[str, Any]]:
        observations: list[dict[str, Any]] = []
        objects_by_track = {
            int(obj["track_id"]): obj
            for obj in objects
            if obj.get("track_id") is not None
        }

        for obj in objects:
            if obj.get("track_id") is None:
                continue
            class_id = int(obj["global_class_id"])
            track_id = int(obj["track_id"])
            observations.append({
                "class_name": str(obj["class_name"]),
                "global_class_id": class_id,
                "source_model": str(obj.get("source_model", "coco")),
                "track_id": track_id,
                "track_key": f"coco:{class_id}:{track_id}",
                "point": self._object_point(obj),
                "tracking_mode": "bytetrack",
                "zone_config_version": zone_config_version,
            })

        # An associated plate can be monitored using the linked vehicle track.
        # Unassociated plates are intentionally excluded: a single plate box
        # does not provide a reliable persistent identity for dwell time.
        for plate in plates:
            vehicle_track_id = plate.get("vehicle_track_id")
            if vehicle_track_id is None:
                continue
            vehicle = objects_by_track.get(int(vehicle_track_id))
            if vehicle is None:
                continue
            observations.append({
                "class_name": "license_plate",
                "global_class_id": int(plate.get("global_class_id", 80)),
                "source_model": "license_plate",
                "track_id": int(vehicle_track_id),
                "track_key": f"license_plate:80:vehicle:{int(vehicle_track_id)}",
                "point": self._object_point(vehicle),
                "tracking_mode": "vehicle_track",
                "registration_number": plate.get("registration_number", ""),
                "ocr_confidence": plate.get("ocr_confidence", 0.0),
                "zone_config_version": zone_config_version,
                "vehicle_class": vehicle.get("class_name", "vehicle"),
            })

        return observations

    def update(
        self,
        *,
        frame_index: int,
        timestamp_sec: float,
        frame_shape: tuple[int, ...],
        objects: list[dict[str, Any]],
        plates: list[dict[str, Any]] | None = None,
        motion_features: dict[str, dict[str, Any]] | None = None,
    ) -> list[dict[str, Any]]:
        """Update dwell state and return newly triggered temporal events."""
        if len(frame_shape) < 2:
            raise ValueError("frame_shape must contain height and width")
        height, width = int(frame_shape[0]), int(frame_shape[1])
        if height <= 0 or width <= 0:
            raise ValueError("frame dimensions must be positive")
        timestamp = float(timestamp_sec)
        if not math.isfinite(timestamp) or timestamp < 0:
            raise ValueError("timestamp_sec must be finite and non-negative")

        motion_features = motion_features or {}
        observations = self._build_observations(
            objects, plates or [], self.zone_config_version
        )
        events: list[dict[str, Any]] = []
        seen_keys: set[tuple[str, str, int, str]] = set()

        for zone in self.zones:
            monitored_ids = self._monitored_ids(zone)
            if not monitored_ids:
                continue
            # Match the project's normalized [0, 1] zone coordinate contract.
            # Keeping this conversion local avoids coupling the temporal module
            # to ZoneManager's JSON persistence implementation.
            polygon_points = []
            for x_norm, y_norm in zone["polygon_normalized"]:
                x_norm, y_norm = float(x_norm), float(y_norm)
                if not (0.0 <= x_norm <= 1.0 and 0.0 <= y_norm <= 1.0):
                    raise ValueError(
                        f"Zone {zone['zone_id']} contains a non-normalized point."
                    )
                polygon_points.append((
                    min(width - 1, max(0, round(x_norm * (width - 1)))),
                    min(height - 1, max(0, round(y_norm * (height - 1)))),
                ))
            if len(polygon_points) < 3:
                raise ValueError(f"Zone {zone['zone_id']} needs at least 3 polygon points.")
            polygon = np.asarray(polygon_points, dtype=np.int32).reshape((-1, 1, 2))

            for observation in observations:
                class_id = int(observation["global_class_id"])
                if class_id not in monitored_ids:
                    continue

                key = (
                    str(zone["zone_id"]),
                    str(observation["source_model"]),
                    class_id,
                    str(observation["track_key"]),
                )
                point = observation["point"]
                signed_distance = float(
                    cv2.pointPolygonTest(
                        polygon,
                        (float(point[0]), float(point[1])),
                        True,
                    )
                )
                previous = self._states.get(key)
                previous_inside = bool(previous["inside"]) if previous else None

                if previous_inside is True:
                    inside = signed_distance > -self.boundary_hysteresis_px
                elif previous_inside is False:
                    inside = signed_distance >= self.boundary_hysteresis_px
                else:
                    inside = signed_distance >= 0.0

                if not inside:
                    self._states.pop(key, None)
                    continue

                if previous is not None:
                    gap = timestamp - float(previous["last_seen_sec"])
                    if gap > self.max_track_missing_seconds:
                        previous = None
                        self._states.pop(key, None)

                if previous is None:
                    previous = {
                        "inside": True,
                        "entered_at_sec": timestamp,
                        "last_seen_sec": timestamp,
                        "loitering_emitted": False,
                        "stationary_emitted": False,
                    }
                    self._states[key] = previous

                previous["inside"] = True
                previous["last_seen_sec"] = timestamp
                seen_keys.add(key)

                dwell_seconds = max(0.0, timestamp - float(previous["entered_at_sec"]))
                loiter_threshold = float(
                    zone.get(
                        "loitering_threshold_seconds",
                        self.default_loitering_threshold,
                    )
                )
                if loiter_threshold <= 0:
                    raise ValueError(
                        f"Zone {zone['zone_id']} has an invalid loitering threshold"
                    )

                if dwell_seconds >= loiter_threshold and not previous["loitering_emitted"]:
                    event_type = (
                        "restricted_zone_loitering"
                        if zone["zone_type"] == "restricted"
                        else "monitored_zone_loitering"
                    )
                    severity = "high" if zone["zone_type"] == "restricted" else "medium"
                    events.append(self._make_event(
                        self.camera_id, zone, observation, event_type, severity,
                        timestamp, frame_index, dwell_seconds,
                        "continuous_zone_dwell_exceeded_threshold",
                    ))
                    previous["loitering_emitted"] = True

                # A stationary stop is a separate movement rule, primarily
                # useful for tracked vehicles. Speeds are image-space px/sec.
                is_vehicle = (
                    observation.get("class_name") in VEHICLE_CLASSES
                    or observation.get("vehicle_class") in VEHICLE_CLASSES
                )
                feature_key = (
                    f"{observation.get('vehicle_class', observation['class_name'])}:"
                    f"{int(observation['track_id'])}"
                )
                features = motion_features.get(feature_key, {})
                stationary_duration = float(
                    features.get("stationary_duration_sec", 0.0)
                )
                average_speed = float(
                    features.get("instantaneous_speed_px_per_sec", 0.0)
                )
                stop_threshold = float(
                    zone.get(
                        "stationary_vehicle_threshold_seconds",
                        self.default_stationary_vehicle_threshold,
                    )
                )
                stationary = (
                    is_vehicle
                    and stationary_duration >= stop_threshold
                    and average_speed <= self.stationary_speed_threshold
                )
                if stationary and not previous["stationary_emitted"]:
                    events.append(self._make_event(
                        self.camera_id, zone, observation,
                        "unusual_vehicle_stop", "medium",
                        timestamp, frame_index, stationary_duration,
                        "vehicle_stationary_duration_exceeded_threshold",
                    ))
                    previous["stationary_emitted"] = True

        # For a track that was not observed in this frame, preserve its state
        # only for the configured short missing interval. On a later return
        # after that interval its dwell starts afresh.
        expired = [
            key for key, state in self._states.items()
            if timestamp - float(state["last_seen_sec"]) > self.max_track_missing_seconds
        ]
        for key in expired:
            self._states.pop(key, None)

        for event in events:
            name = event["event_type"]
            self._event_counts[name] = self._event_counts.get(name, 0) + 1
        return events

    def reset(self) -> None:
        self._states.clear()
        self._event_counts.clear()

    def get_statistics(self) -> dict[str, Any]:
        return {
            "total_events": sum(self._event_counts.values()),
            "event_type_counts": dict(self._event_counts),
            "active_zone_track_states": len(self._states),
        }
