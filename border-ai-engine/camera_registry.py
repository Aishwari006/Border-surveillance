from __future__ import annotations

import json
import os
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


_CAMERA_ID_PATTERN = re.compile(r"^[A-Za-z0-9_-]{1,64}$")


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _validate_camera_id(camera_id: str) -> str:
    camera_id = str(camera_id).strip()
    if not _CAMERA_ID_PATTERN.fullmatch(camera_id):
        raise ValueError(
            "camera_id must contain only letters, numbers, underscores or hyphens "
            "and be between 1 and 64 characters."
        )
    return camera_id


def _atomic_write_json(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary_path = path.with_suffix(path.suffix + ".tmp")

    with temporary_path.open("w", encoding="utf-8") as file:
        json.dump(payload, file, indent=4, ensure_ascii=False)
        file.write("\n")

    os.replace(temporary_path, path)


class CameraRegistry:
    """
    Local JSON-backed camera registry.

    The registry stores camera metadata only. Camera-specific zone polygons
    are stored separately by ZoneManager.
    """

    def __init__(self, config_dir: str | Path):
        self.config_dir = Path(config_dir)
        self.config_dir.mkdir(parents=True, exist_ok=True)
        self.registry_path = self.config_dir / "cameras.json"

    def _load(self) -> dict[str, Any]:
        if not self.registry_path.exists():
            return {"schema_version": 1, "cameras": {}}

        try:
            with self.registry_path.open("r", encoding="utf-8") as file:
                payload = json.load(file)
        except json.JSONDecodeError as exc:
            raise ValueError(
                f"Camera registry is not valid JSON: {self.registry_path}"
            ) from exc

        if not isinstance(payload, dict) or not isinstance(
            payload.get("cameras"), dict
        ):
            raise ValueError(
                f"Unexpected camera registry structure: {self.registry_path}"
            )

        return payload

    def _save(self, payload: dict[str, Any]) -> None:
        _atomic_write_json(self.registry_path, payload)

    def register_camera(
        self,
        camera_id: str,
        name: str,
        frame_width: int,
        frame_height: int,
        fps: float | None = None,
        location: str = "",
        description: str = "",
        enabled: bool = True,
    ) -> dict[str, Any]:
        camera_id = _validate_camera_id(camera_id)
        name = str(name).strip()

        if not name:
            raise ValueError("Camera name cannot be empty.")

        frame_width = int(frame_width)
        frame_height = int(frame_height)

        if frame_width <= 0 or frame_height <= 0:
            raise ValueError("Camera frame dimensions must be positive.")

        payload = self._load()
        cameras = payload["cameras"]

        if camera_id in cameras:
            raise FileExistsError(
                f"Camera {camera_id} is already registered. "
                "Use update_camera() to change its metadata."
            )

        now = _utc_now()
        camera = {
            "camera_id": camera_id,
            "name": name,
            "location": str(location).strip(),
            "description": str(description).strip(),
            "frame_width": frame_width,
            "frame_height": frame_height,
            "fps": float(fps) if fps is not None and float(fps) > 0 else None,
            "enabled": bool(enabled),
            "created_at": now,
            "updated_at": now,
        }

        cameras[camera_id] = camera
        self._save(payload)
        return camera

    def get_camera(self, camera_id: str) -> dict[str, Any] | None:
        camera_id = _validate_camera_id(camera_id)
        return self._load()["cameras"].get(camera_id)

    def list_cameras(self) -> list[dict[str, Any]]:
        cameras = self._load()["cameras"]
        return [
            cameras[camera_id]
            for camera_id in sorted(cameras)
        ]

    def update_camera(self, camera_id: str, **changes: Any) -> dict[str, Any]:
        camera_id = _validate_camera_id(camera_id)
        allowed_fields = {
            "name",
            "location",
            "description",
            "frame_width",
            "frame_height",
            "fps",
            "enabled",
        }

        unknown_fields = set(changes) - allowed_fields
        if unknown_fields:
            raise ValueError(
                f"Unsupported camera fields: {sorted(unknown_fields)}"
            )

        payload = self._load()
        camera = payload["cameras"].get(camera_id)

        if camera is None:
            raise KeyError(f"Camera {camera_id} is not registered.")

        for field, value in changes.items():
            if field == "name":
                value = str(value).strip()
                if not value:
                    raise ValueError("Camera name cannot be empty.")
            elif field in {"frame_width", "frame_height"}:
                value = int(value)
                if value <= 0:
                    raise ValueError(f"{field} must be positive.")
            elif field == "fps":
                value = float(value) if value is not None else None
                if value is not None and value <= 0:
                    raise ValueError("fps must be positive or None.")
            elif field == "enabled":
                value = bool(value)
            else:
                value = str(value).strip()

            camera[field] = value

        camera["updated_at"] = _utc_now()
        self._save(payload)
        return camera
