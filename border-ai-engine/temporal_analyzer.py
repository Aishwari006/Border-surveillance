"""Track-level temporal feature extraction for the border-surveillance pipeline.

Consumes ByteTrack objects already produced by the detector pipeline. It does
not load or run any detection or tracking models.

All speed and distance values are in image pixels (px / px-per-second), not
real-world metres. Metric speed requires camera calibration / homography.
"""
from __future__ import annotations

import math
from collections import deque
from dataclasses import dataclass, field
from typing import Any

import numpy as np


@dataclass
class _TrackMotionState:
    samples: deque = field(default_factory=lambda: deque(maxlen=120))
    segment_speeds: deque = field(default_factory=lambda: deque(maxlen=60))
    stationary_since_sec: float | None = None
    last_seen_sec: float | None = None
    last_heading_deg: float | None = None
    direction_changes: int = 0


class TemporalAnalyzer:
    """Maintain a rolling trajectory and derive temporal features per track."""

    def __init__(
        self,
        stationary_speed_threshold_px_per_sec: float = 5.0,
        history_window_seconds: float = 10.0,
        max_track_missing_seconds: float = 2.0,
        direction_change_threshold_deg: float = 35.0,
        max_samples_per_track: int = 120,
    ) -> None:
        if stationary_speed_threshold_px_per_sec < 0:
            raise ValueError("stationary speed threshold cannot be negative")
        if history_window_seconds <= 0:
            raise ValueError("history_window_seconds must be positive")
        if max_track_missing_seconds < 0:
            raise ValueError("max_track_missing_seconds cannot be negative")
        if not 0 <= direction_change_threshold_deg <= 180:
            raise ValueError("direction change threshold must be between 0 and 180")

        self.stationary_speed_threshold = float(stationary_speed_threshold_px_per_sec)
        self.history_window_seconds = float(history_window_seconds)
        self.max_track_missing_seconds = float(max_track_missing_seconds)
        self.direction_change_threshold = float(direction_change_threshold_deg)
        self.max_samples_per_track = max(2, int(max_samples_per_track))
        self._states: dict[tuple[str, int], _TrackMotionState] = {}

    @staticmethod
    def _track_key(obj: dict[str, Any]) -> tuple[str, int] | None:
        track_id = obj.get("track_id")
        if track_id is None:
            return None
        return str(obj.get("class_name", "unknown")), int(track_id)

    @staticmethod
    def _get_point(obj: dict[str, Any]) -> tuple[float, float]:
        footpoint = obj.get("footpoint")
        if footpoint is not None and len(footpoint) == 2:
            return float(footpoint[0]), float(footpoint[1])
        x1, y1, x2, y2 = map(float, obj["bbox_xyxy"])
        return (x1 + x2) / 2.0, y2

    @staticmethod
    def _heading_and_distance(
        first: tuple[float, float], second: tuple[float, float]
    ) -> tuple[float, float]:
        dx = second[0] - first[0]
        dy = second[1] - first[1]
        distance = math.hypot(dx, dy)
        # 0 degrees points right; positive angle follows image-coordinate y-down.
        heading = math.degrees(math.atan2(dy, dx)) if distance > 0 else 0.0
        return heading, distance

    @staticmethod
    def _angle_difference(first: float, second: float) -> float:
        return abs((second - first + 180.0) % 360.0 - 180.0)

    def update(
        self,
        objects: list[dict[str, Any]],
        timestamp_sec: float,
    ) -> dict[str, dict[str, Any]]:
        """Update motion histories and return features keyed by ``class:track_id``."""
        timestamp = float(timestamp_sec)
        if not math.isfinite(timestamp) or timestamp < 0:
            raise ValueError("timestamp_sec must be a finite non-negative value")

        features: dict[str, dict[str, Any]] = {}
        seen: set[tuple[str, int]] = set()

        for obj in objects:
            key = self._track_key(obj)
            if key is None:
                # No stable identity means no reliable trajectory.
                continue

            class_name, track_id = key
            state = self._states.get(key)
            if state is None:
                state = _TrackMotionState(
                    samples=deque(maxlen=self.max_samples_per_track),
                    segment_speeds=deque(maxlen=60),
                )
                self._states[key] = state

            point = self._get_point(obj)
            previous_sample = state.samples[-1] if state.samples else None

            # A long disappearance breaks continuity; don't infer movement
            # across an interval with no observations.
            if (
                state.last_seen_sec is not None
                and timestamp - state.last_seen_sec > self.max_track_missing_seconds
            ):
                state.samples.clear()
                state.segment_speeds.clear()
                state.stationary_since_sec = None
                state.last_heading_deg = None
                state.direction_changes = 0
                previous_sample = None

            instantaneous_speed = 0.0
            heading_deg = None
            if previous_sample is not None:
                previous_time, previous_x, previous_y = previous_sample
                delta_time = timestamp - float(previous_time)
                if delta_time > 0:
                    heading_deg, distance = self._heading_and_distance(
                        (float(previous_x), float(previous_y)), point
                    )
                    instantaneous_speed = distance / delta_time
                    state.segment_speeds.append(instantaneous_speed)

                    if distance > 0.5 and state.last_heading_deg is not None:
                        if self._angle_difference(
                            state.last_heading_deg, heading_deg
                        ) >= self.direction_change_threshold:
                            state.direction_changes += 1
                    if distance > 0.5:
                        state.last_heading_deg = heading_deg

            if instantaneous_speed <= self.stationary_speed_threshold:
                if state.stationary_since_sec is None:
                    state.stationary_since_sec = timestamp
            else:
                state.stationary_since_sec = None

            state.samples.append((timestamp, point[0], point[1]))
            state.last_seen_sec = timestamp
            seen.add(key)

            # Keep only the configured time window, retaining at least two
            # points when available for movement calculations.
            while (
                len(state.samples) > 2
                and timestamp - float(state.samples[0][0]) > self.history_window_seconds
            ):
                state.samples.popleft()

            samples = list(state.samples)
            trajectory_length = 0.0
            for left, right in zip(samples, samples[1:]):
                trajectory_length += math.hypot(
                    float(right[1]) - float(left[1]),
                    float(right[2]) - float(left[2]),
                )

            duration = (
                float(samples[-1][0]) - float(samples[0][0])
                if len(samples) >= 2 else 0.0
            )
            average_speed = trajectory_length / duration if duration > 0 else 0.0
            speed_values = list(state.segment_speeds)
            speed_variance = float(np.var(speed_values)) if speed_values else 0.0
            stationary_duration = (
                max(0.0, timestamp - state.stationary_since_sec)
                if state.stationary_since_sec is not None else 0.0
            )

            features[f"{class_name}:{track_id}"] = {
                "class_name": class_name,
                "track_id": track_id,
                "timestamp_sec": timestamp,
                "position_px": [round(point[0], 3), round(point[1], 3)],
                "instantaneous_speed_px_per_sec": round(instantaneous_speed, 3),
                "average_speed_px_per_sec": round(average_speed, 3),
                "speed_variance_px2_per_sec2": round(speed_variance, 3),
                "heading_deg": round(heading_deg, 2) if heading_deg is not None else None,
                "trajectory_length_px": round(trajectory_length, 3),
                "history_duration_sec": round(duration, 3),
                "direction_changes": int(state.direction_changes),
                "stationary_duration_sec": round(stationary_duration, 3),
                "sample_count": len(samples),
                "measurement_units": "image_pixels",
            }

        # Keep only recently seen tracks; prevent unbounded per-video growth.
        stale = [
            key for key, state in self._states.items()
            if state.last_seen_sec is not None
            and timestamp - state.last_seen_sec > self.max_track_missing_seconds
            and key not in seen
        ]
        for key in stale:
            self._states.pop(key, None)

        return features

    def reset(self) -> None:
        """Clear temporal state at the start of a new video-analysis session."""
        self._states.clear()

    def get_active_track_count(self) -> int:
        return len(self._states)
