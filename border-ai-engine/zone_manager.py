from __future__ import annotations

import json
import math
import os
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable

from class_catalog import get_default_class_catalog, resolve_class_selection


_VALID_ZONE_TYPES = {"restricted", "monitored", "permitted"}
_CAMERA_ID_PATTERN = re.compile(r"^[A-Za-z0-9_-]{1,64}$")


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _validate_camera_id(camera_id: str) -> str:
    camera_id = str(camera_id).strip()
    if not _CAMERA_ID_PATTERN.fullmatch(camera_id):
        raise ValueError("Invalid camera_id.")
    return camera_id


def _atomic_write_json(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary_path = path.with_suffix(path.suffix + ".tmp")
    with temporary_path.open("w", encoding="utf-8") as file:
        json.dump(payload, file, indent=4, ensure_ascii=False)
        file.write("\n")
    os.replace(temporary_path, path)


def validate_normalized_polygon(
    polygon: Iterable[Iterable[float]],
) -> list[list[float]]:
    points: list[list[float]] = []
    for point in polygon:
        values = list(point)
        if len(values) != 2:
            raise ValueError("Each polygon point must contain exactly [x, y].")
        x, y = float(values[0]), float(values[1])
        if not math.isfinite(x) or not math.isfinite(y):
            raise ValueError("Polygon coordinates must be finite numbers.")
        if not (0.0 <= x <= 1.0 and 0.0 <= y <= 1.0):
            raise ValueError("Normalized polygon coordinates must be between 0 and 1.")
        points.append([round(x, 8), round(y, 8)])

    if len(points) < 3:
        raise ValueError("A zone polygon must contain at least three points.")

    area_twice = 0.0
    for index, point in enumerate(points):
        next_point = points[(index + 1) % len(points)]
        area_twice += point[0] * next_point[1] - next_point[0] * point[1]
    if abs(area_twice) < 1e-8:
        raise ValueError("The polygon has zero area; draw a larger polygon.")

    return points


def pixels_to_normalized(
    polygon_pixels: Iterable[Iterable[float]],
    frame_width: int,
    frame_height: int,
) -> list[list[float]]:
    frame_width, frame_height = int(frame_width), int(frame_height)
    if frame_width <= 0 or frame_height <= 0:
        raise ValueError("Frame dimensions must be positive.")

    normalized = []
    for point in polygon_pixels:
        values = list(point)
        if len(values) != 2:
            raise ValueError("Each point must contain [x, y].")
        x, y = float(values[0]), float(values[1])
        if not (0 <= x < frame_width and 0 <= y < frame_height):
            raise ValueError(
                f"Point {(x, y)} is outside the frame {frame_width}x{frame_height}."
            )
        normalized.append([x / frame_width, y / frame_height])
    return validate_normalized_polygon(normalized)


def normalized_to_pixels(
    polygon_normalized: Iterable[Iterable[float]],
    frame_width: int,
    frame_height: int,
) -> list[tuple[int, int]]:
    frame_width, frame_height = int(frame_width), int(frame_height)
    if frame_width <= 0 or frame_height <= 0:
        raise ValueError("Frame dimensions must be positive.")
    polygon = validate_normalized_polygon(polygon_normalized)
    return [
        (
            min(frame_width - 1, max(0, round(x * (frame_width - 1)))),
            min(frame_height - 1, max(0, round(y * (frame_height - 1)))),
        )
        for x, y in polygon
    ]


def normalize_monitored_classes(
    monitored_classes: list[Any] | None,
) -> list[dict[str, Any]]:
    """Return selected classes with stable IDs and model provenance.

    The editor passes catalog records. For convenience, callers may also pass
    global class IDs, class names, selection keys, or group names. None/empty
    means all classes, so every zone has a complete default class scope.
    """
    catalog = get_default_class_catalog()

    if monitored_classes is None or len(monitored_classes) == 0:
        selected = catalog
    elif all(isinstance(item, dict) for item in monitored_classes):
        selected_by_id: dict[int, dict[str, Any]] = {}
        for raw in monitored_classes:
            try:
                class_id = int(raw["global_class_id"])
            except (KeyError, TypeError, ValueError) as exc:
                raise ValueError("Each selected class needs a valid global_class_id.") from exc
            canonical = next(
                (entry for entry in catalog if entry["global_class_id"] == class_id),
                None,
            )
            if canonical is None:
                raise ValueError(f"Unknown global class ID: {class_id}.")
            # Keep the name/source used by the active weights, while validating
            # the stable source and local class ID against the expected mapping.
            if raw.get("source_model") != canonical["source_model"]:
                raise ValueError(
                    f"Class ID {class_id} must come from {canonical['source_model']}."
                )
            if int(raw.get("model_class_id", -1)) != canonical["model_class_id"]:
                raise ValueError(f"Invalid model_class_id for global class ID {class_id}.")
            entry = dict(canonical)
            entry["class_name"] = str(raw.get("class_name", canonical["class_name"]))
            if raw.get("model_class_name") is not None:
                entry["model_class_name"] = str(raw["model_class_name"])
            entry["display_label"] = str(raw.get("display_label", entry["display_label"]))
            selected_by_id[class_id] = entry
        selected = [selected_by_id[key] for key in sorted(selected_by_id)]
    else:
        selected = resolve_class_selection(
            ",".join(str(item) for item in monitored_classes), catalog
        )

    # Store only the fields needed by downstream zone/event logic.
    return [
        {
            "global_class_id": int(item["global_class_id"]),
            "model_class_id": int(item["model_class_id"]),
            "source_model": str(item["source_model"]),
            "class_name": str(item["class_name"]),
            "selection_key": str(item["selection_key"]),
        }
        for item in selected
    ]


class ZoneManager:
    """JSON-backed, versioned polygon zones and class scopes per camera."""

    def __init__(self, config_dir: str | Path):
        self.config_dir = Path(config_dir)
        self.config_dir.mkdir(parents=True, exist_ok=True)

    def _camera_dir(self, camera_id: str) -> Path:
        return self.config_dir / _validate_camera_id(camera_id)

    def _zones_path(self, camera_id: str) -> Path:
        return self._camera_dir(camera_id) / "zones.json"

    def get_config(self, camera_id: str) -> dict[str, Any]:
        camera_id = _validate_camera_id(camera_id)
        path = self._zones_path(camera_id)
        if not path.exists():
            return {
                "schema_version": 2,
                "camera_id": camera_id,
                "config_version": 0,
                "coordinate_space": "normalized_0_1",
                "class_catalog_version": 1,
                "zones": [],
            }

        try:
            with path.open("r", encoding="utf-8") as file:
                payload = json.load(file)
        except json.JSONDecodeError as exc:
            raise ValueError(f"Invalid zone configuration: {path}") from exc

        if payload.get("camera_id") != camera_id:
            raise ValueError(f"Zone configuration camera_id mismatch in {path}.")
        if not isinstance(payload.get("zones"), list):
            raise ValueError(f"Expected a zones list in {path}.")

        # Migrate the previous patch's name-only class list in memory.
        migrated = False
        for zone in payload["zones"]:
            old_classes = zone.get("monitored_classes")
            if isinstance(old_classes, list) and old_classes and isinstance(old_classes[0], str):
                zone["monitored_classes"] = normalize_monitored_classes(old_classes)
                migrated = True
            elif "monitored_classes" not in zone:
                zone["monitored_classes"] = normalize_monitored_classes(None)
                migrated = True
        if migrated:
            payload["schema_version"] = 2
            payload["class_catalog_version"] = 1
            payload["config_version"] = int(payload.get("config_version", 0)) + 1
            payload["updated_at"] = _utc_now()
            self._save_config(payload)

        return payload

    def _save_config(self, payload: dict[str, Any]) -> None:
        camera_id = _validate_camera_id(payload["camera_id"])
        _atomic_write_json(self._zones_path(camera_id), payload)

    def list_zones(self, camera_id: str) -> list[dict[str, Any]]:
        return self.get_config(camera_id)["zones"]

    def get_zone(self, camera_id: str, zone_id: str) -> dict[str, Any] | None:
        for zone in self.list_zones(camera_id):
            if zone["zone_id"] == zone_id:
                return zone
        return None

    def add_zone(
        self,
        camera_id: str,
        name: str,
        zone_type: str,
        polygon_normalized: Iterable[Iterable[float]],
        monitored_classes: list[Any] | None = None,
        zone_id: str | None = None,
        enabled: bool = True,
    ) -> dict[str, Any]:
        camera_id = _validate_camera_id(camera_id)
        name = str(name).strip()
        zone_type = str(zone_type).strip().lower()
        if not name:
            raise ValueError("Zone name cannot be empty.")
        if zone_type not in _VALID_ZONE_TYPES:
            raise ValueError(f"zone_type must be one of {sorted(_VALID_ZONE_TYPES)}.")

        polygon = validate_normalized_polygon(polygon_normalized)
        class_records = normalize_monitored_classes(monitored_classes)

        config = self.get_config(camera_id)
        existing_ids = {zone["zone_id"] for zone in config["zones"]}
        if zone_id is None:
            existing_numbers = []
            for existing_id in existing_ids:
                match = re.fullmatch(r"ZONE_(\d+)", existing_id)
                if match:
                    existing_numbers.append(int(match.group(1)))
            zone_id = f"ZONE_{max(existing_numbers, default=0) + 1:03d}"
        else:
            zone_id = str(zone_id).strip()
        if not zone_id or zone_id in existing_ids:
            raise ValueError(f"Zone ID is empty or already exists: {zone_id}")

        now = _utc_now()
        zone = {
            "zone_id": zone_id,
            "name": name,
            "zone_type": zone_type,
            "polygon_normalized": polygon,
            "monitored_classes": class_records,
            "monitored_global_class_ids": [item["global_class_id"] for item in class_records],
            "enabled": bool(enabled),
            "created_at": now,
            "updated_at": now,
        }
        config["zones"].append(zone)
        config["schema_version"] = 2
        config["class_catalog_version"] = 1
        config["config_version"] = int(config.get("config_version", 0)) + 1
        config["updated_at"] = now
        self._save_config(config)
        return zone

    def add_zone_from_pixels(
        self,
        camera_id: str,
        name: str,
        zone_type: str,
        polygon_pixels: Iterable[Iterable[float]],
        frame_width: int,
        frame_height: int,
        monitored_classes: list[Any] | None = None,
    ) -> dict[str, Any]:
        polygon_normalized = pixels_to_normalized(polygon_pixels, frame_width, frame_height)
        return self.add_zone(
            camera_id=camera_id,
            name=name,
            zone_type=zone_type,
            polygon_normalized=polygon_normalized,
            monitored_classes=monitored_classes,
        )

    def update_zone(self, camera_id: str, zone_id: str, **changes: Any) -> dict[str, Any]:
        allowed_fields = {"name", "zone_type", "polygon_normalized", "monitored_classes", "enabled"}
        unknown_fields = set(changes) - allowed_fields
        if unknown_fields:
            raise ValueError(f"Unsupported zone fields: {sorted(unknown_fields)}")

        config = self.get_config(camera_id)
        zone = next((item for item in config["zones"] if item["zone_id"] == zone_id), None)
        if zone is None:
            raise KeyError(f"Zone {zone_id} does not exist for {camera_id}.")

        for field, value in changes.items():
            if field == "name":
                value = str(value).strip()
                if not value:
                    raise ValueError("Zone name cannot be empty.")
            elif field == "zone_type":
                value = str(value).strip().lower()
                if value not in _VALID_ZONE_TYPES:
                    raise ValueError(f"zone_type must be one of {sorted(_VALID_ZONE_TYPES)}.")
            elif field == "polygon_normalized":
                value = validate_normalized_polygon(value)
            elif field == "monitored_classes":
                value = normalize_monitored_classes(value)
                zone["monitored_global_class_ids"] = [item["global_class_id"] for item in value]
            elif field == "enabled":
                value = bool(value)
            zone[field] = value

        now = _utc_now()
        zone["updated_at"] = now
        config["schema_version"] = 2
        config["class_catalog_version"] = 1
        config["config_version"] = int(config.get("config_version", 0)) + 1
        config["updated_at"] = now
        self._save_config(config)
        return zone

    def delete_zone(self, camera_id: str, zone_id: str) -> None:
        config = self.get_config(camera_id)
        original_count = len(config["zones"])
        config["zones"] = [zone for zone in config["zones"] if zone["zone_id"] != zone_id]
        if len(config["zones"]) == original_count:
            raise KeyError(f"Zone {zone_id} does not exist for {camera_id}.")
        now = _utc_now()
        config["config_version"] = int(config.get("config_version", 0)) + 1
        config["updated_at"] = now
        self._save_config(config)
