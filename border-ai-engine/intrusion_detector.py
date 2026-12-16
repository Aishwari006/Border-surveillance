"""Camera-zone intrusion and presence event detection.

This module consumes detections already produced by the existing three-model
pipeline. It does not load or run any models.

Tracked COCO objects generate zone entry/exit transitions. License plates use
the associated vehicle's ByteTrack ID and ground-contact point when available.
Untracked detections (currently faces and unassociated plates) generate
rate-limited zone-presence observations, not entry/exit claims.
"""
from __future__ import annotations

import uuid
from collections import Counter
from typing import Any

import cv2
import numpy as np

from zone_manager import normalized_to_pixels


class IntrusionDetector:
    """Evaluate tracked detections against a camera's configured zones."""

    def __init__(
        self,
        camera_id: str,
        zones: list[dict[str, Any]],
        zone_config_version: int,
        boundary_hysteresis_px: float = 3.0,
        max_track_missing_seconds: float = 2.0,
        untracked_presence_cooldown_seconds: float = 5.0,
    ) -> None:
        self.camera_id = str(camera_id)
        self.zones = [
            zone for zone in zones
            if zone.get("enabled", True)
            and zone.get("zone_type") in {"restricted", "monitored"}
        ]
        self.zone_config_version = int(zone_config_version)
        self.boundary_hysteresis_px = max(0.0, float(boundary_hysteresis_px))
        self.max_track_missing_seconds = max(0.0, float(max_track_missing_seconds))
        self.untracked_presence_cooldown_seconds = max(
            0.0, float(untracked_presence_cooldown_seconds)
        )

        # (zone_id, source_model, global_class_id, track_id) -> state
        self._track_zone_states: dict[tuple[str, str, int, str], dict[str, Any]] = {}

        # (zone_id, source_model, global_class_id) -> last event timestamp
        # for detections that do not yet have stable track IDs.
        self._presence_last_emitted: dict[tuple[str, str, int], float] = {}

        self.event_type_counts: Counter[str] = Counter()

    @staticmethod
    def _bbox_center(bbox: list[float] | tuple[float, ...]) -> tuple[float, float]:
        x1, y1, x2, y2 = map(float, bbox)
        return (x1 + x2) / 2.0, (y1 + y2) / 2.0

    @staticmethod
    def _class_ids_for_zone(zone: dict[str, Any]) -> set[int]:
        raw_ids = zone.get("monitored_global_class_ids")
        if raw_ids is not None:
            return {int(value) for value in raw_ids}

        class_records = zone.get("monitored_classes", [])
        if class_records and isinstance(class_records[0], dict):
            return {int(item["global_class_id"]) for item in class_records}

        # Compatibility with older configuration files that stored class names.
        # The current zone-manager migrates these to records, but don't silently
        # monitor nothing if an older file reaches this module.
        return set()

    def _make_event(
        self,
        *,
        zone: dict[str, Any],
        observation: dict[str, Any],
        event_type: str,
        severity: str,
        frame_index: int,
        timestamp_sec: float,
        point: tuple[float, float],
        trigger_reason: str,
    ) -> dict[str, Any]:
        return {
            "event_id": str(uuid.uuid4()),
            "camera_id": self.camera_id,
            "zone_config_version": self.zone_config_version,
            "zone_id": zone["zone_id"],
            "zone_name": zone.get("name", zone["zone_id"]),
            "zone_type": zone.get("zone_type", "restricted"),
            "event_type": event_type,
            "severity": severity,
            "trigger_reason": trigger_reason,
            "class_name": observation["class_name"],
            "global_class_id": int(observation["global_class_id"]),
            "source_model": observation["source_model"],
            "track_id": observation.get("track_id"),
            "tracking_mode": observation.get("tracking_mode", "frame_presence"),
            "timestamp_sec": round(float(timestamp_sec), 4),
            "frame_index": int(frame_index),
            "point_xy": [round(float(point[0]), 2), round(float(point[1]), 2)],
            "detection_confidence": round(float(observation.get("confidence", 0.0)), 4),
            "registration_number": observation.get("registration_number", ""),
            "ocr_confidence": round(float(observation.get("ocr_confidence", 0.0)), 4),
            "review_status": "pending",
        }

    def _build_observations(
        self,
        objects: list[dict[str, Any]],
        plates: list[dict[str, Any]],
        faces: list[dict[str, Any]],
    ) -> list[dict[str, Any]]:
        observations: list[dict[str, Any]] = []

        vehicles_by_track = {
            int(item["track_id"]): item
            for item in objects
            if item.get("track_id") is not None
            and item.get("class_name") in {"car", "motorcycle", "bus", "truck"}
        }

        # COCO detections: ByteTrack is the source of stable IDs.
        for item in objects:
            bbox = item["bbox_xyxy"]
            footpoint = item.get("footpoint")
            point = (
                (float(footpoint[0]), float(footpoint[1]))
                if footpoint is not None
                else self._bbox_center(bbox)
            )
            track_id = item.get("track_id")
            observations.append({
                "class_name": str(item["class_name"]),
                "global_class_id": int(item["global_class_id"]),
                "source_model": str(item.get("source_model", "coco")),
                "confidence": float(item.get("confidence", 0.0)),
                "point": point,
                "track_id": int(track_id) if track_id is not None else None,
                "track_key": (
                    f"coco:{int(item['global_class_id'])}:{int(track_id)}"
                    if track_id is not None else None
                ),
                "tracking_mode": "bytetrack" if track_id is not None else "frame_presence",
            })

        # Plate detections are spatially evaluated at the associated vehicle's
        # footpoint, and use that vehicle's track ID. This avoids using a plate
        # crop's location as a ground-plane position.
        for plate in plates:
            vehicle_track_id = plate.get("vehicle_track_id")
            vehicle = (
                vehicles_by_track.get(int(vehicle_track_id))
                if vehicle_track_id is not None else None
            )
            if vehicle is not None:
                footpoint = vehicle.get("footpoint")
                point = (
                    (float(footpoint[0]), float(footpoint[1]))
                    if footpoint is not None
                    else self._bbox_center(vehicle["bbox_xyxy"])
                )
                track_key = f"license_plate:80:vehicle:{int(vehicle_track_id)}"
                tracking_mode = "vehicle_track"
            else:
                point = self._bbox_center(plate["bbox_xyxy"])
                track_key = None
                tracking_mode = "frame_presence"

            observations.append({
                "class_name": "license_plate",
                "global_class_id": int(plate.get("global_class_id", 80)),
                "source_model": "license_plate",
                "confidence": float(plate.get("confidence", 0.0)),
                "point": point,
                "track_id": int(vehicle_track_id) if vehicle is not None else None,
                "track_key": track_key,
                "tracking_mode": tracking_mode,
                "registration_number": plate.get("registration_number", ""),
                "ocr_confidence": plate.get("ocr_confidence", 0.0),
            })

        # The current face model produces frame-level boxes, not track IDs.
        # These observations are therefore rate-limited presence events only.
        for face in faces:
            observations.append({
                "class_name": "face",
                "global_class_id": int(face.get("global_class_id", 81)),
                "source_model": "face_detection",
                "confidence": float(face.get("confidence", 0.0)),
                "point": self._bbox_center(face["bbox_xyxy"]),
                "track_id": None,
                "track_key": None,
                "tracking_mode": "frame_presence",
            })

        return observations

    def _signed_polygon_distance(
        self,
        polygon: np.ndarray,
        point: tuple[float, float],
    ) -> float:
        return float(
            cv2.pointPolygonTest(
                polygon,
                (float(point[0]), float(point[1])),
                True,
            )
        )

    def _classify_with_hysteresis(
        self,
        signed_distance: float,
        previous_inside: bool | None,
    ) -> bool:
        margin = self.boundary_hysteresis_px
        if previous_inside is None:
            # First observation: boundary itself counts as inside.
            return signed_distance >= 0.0
        if previous_inside:
            # Once inside, require a clear move outside the boundary.
            return signed_distance > -margin
        # Once outside, require a clear move into the zone.
        return signed_distance >= margin

    def update(
        self,
        *,
        frame_index: int,
        timestamp_sec: float,
        frame_shape: tuple[int, ...],
        objects: list[dict[str, Any]],
        plates: list[dict[str, Any]],
        faces: list[dict[str, Any]],
    ) -> list[dict[str, Any]]:
        """Process one frame and return security-zone events created on it."""
        if len(frame_shape) < 2:
            raise ValueError("frame_shape must contain at least height and width.")

        height, width = int(frame_shape[0]), int(frame_shape[1])
        if height <= 0 or width <= 0:
            raise ValueError("Frame dimensions must be positive.")

        observations = self._build_observations(objects, plates, faces)
        events: list[dict[str, Any]] = []

        # Deduplicate multiple same-class observations that share one track in
        # one frame (e.g. duplicate plate boxes associated with the same car).
        for zone in self.zones:
            monitored_ids = self._class_ids_for_zone(zone)
            if not monitored_ids:
                continue

            polygon_points = normalized_to_pixels(
                zone["polygon_normalized"], width, height
            )
            polygon = np.asarray(polygon_points, dtype=np.int32).reshape((-1, 1, 2))
            observed_track_keys: set[str] = set()

            for observation in observations:
                global_class_id = int(observation["global_class_id"])
                if global_class_id not in monitored_ids:
                    continue

                point = observation["point"]
                signed_distance = self._signed_polygon_distance(polygon, point)
                track_key = observation.get("track_key")

                if track_key is None:
                    if signed_distance >= 0.0:
                        cooldown_key = (
                            str(zone["zone_id"]),
                            str(observation["source_model"]),
                            global_class_id,
                        )
                        last_emitted = self._presence_last_emitted.get(cooldown_key)
                        cooldown_elapsed = (
                            last_emitted is None
                            or timestamp_sec - last_emitted >= self.untracked_presence_cooldown_seconds
                        )
                        if cooldown_elapsed:
                            event_type = (
                                "restricted_zone_presence"
                                if zone["zone_type"] == "restricted"
                                else "monitored_zone_presence"
                            )
                            severity = "medium" if zone["zone_type"] == "restricted" else "low"
                            events.append(self._make_event(
                                zone=zone,
                                observation=observation,
                                event_type=event_type,
                                severity=severity,
                                frame_index=frame_index,
                                timestamp_sec=timestamp_sec,
                                point=point,
                                trigger_reason="untracked_detection_inside_zone",
                            ))
                            self._presence_last_emitted[cooldown_key] = float(timestamp_sec)
                    continue

                track_state_key = (
                    str(zone["zone_id"]),
                    str(observation["source_model"]),
                    global_class_id,
                    str(track_key),
                )
                if track_key in observed_track_keys:
                    continue
                observed_track_keys.add(track_key)

                previous = self._track_zone_states.get(track_state_key)
                previous_inside: bool | None = None
                if previous is not None:
                    age = float(timestamp_sec) - float(previous["last_seen_sec"])
                    if age <= self.max_track_missing_seconds:
                        previous_inside = bool(previous["inside"])
                    else:
                        previous = None

                inside = self._classify_with_hysteresis(
                    signed_distance,
                    previous_inside,
                )

                if previous is None:
                    # The video may begin with an object already inside a zone.
                    # Record presence, but never mislabel it as an entry event.
                    if inside:
                        event_type = (
                            "restricted_zone_presence"
                            if zone["zone_type"] == "restricted"
                            else "monitored_zone_presence"
                        )
                        severity = "medium" if zone["zone_type"] == "restricted" else "low"
                        events.append(self._make_event(
                            zone=zone,
                            observation=observation,
                            event_type=event_type,
                            severity=severity,
                            frame_index=frame_index,
                            timestamp_sec=timestamp_sec,
                            point=point,
                            trigger_reason="first_observed_inside_zone",
                        ))
                elif inside != previous_inside:
                    if zone["zone_type"] == "restricted":
                        event_type = (
                            "restricted_zone_entry" if inside else "restricted_zone_exit"
                        )
                        severity = "high" if inside else "low"
                    else:
                        event_type = "monitored_zone_entry" if inside else "monitored_zone_exit"
                        severity = "low"

                    events.append(self._make_event(
                        zone=zone,
                        observation=observation,
                        event_type=event_type,
                        severity=severity,
                        frame_index=frame_index,
                        timestamp_sec=timestamp_sec,
                        point=point,
                        trigger_reason="outside_to_inside" if inside else "inside_to_outside",
                    ))

                self._track_zone_states[track_state_key] = {
                    "inside": inside,
                    "last_seen_sec": float(timestamp_sec),
                    "last_seen_frame": int(frame_index),
                }

        # Remove expired states so a reused ByteTrack ID is treated as a new
        # observation, not as a continuation of a stale trajectory.
        expired = [
            key for key, state in self._track_zone_states.items()
            if float(timestamp_sec) - float(state["last_seen_sec"])
            > self.max_track_missing_seconds
        ]
        for key in expired:
            self._track_zone_states.pop(key, None)

        for event in events:
            self.event_type_counts[event["event_type"]] += 1

        return events

    def get_statistics(self) -> dict[str, Any]:
        return {
            "total_events": int(sum(self.event_type_counts.values())),
            "event_type_counts": dict(self.event_type_counts),
        }
