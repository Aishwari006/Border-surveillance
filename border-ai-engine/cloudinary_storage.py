"""Cloudinary upload helper used by the trusted GPU worker.

The worker reads Cloudinary credentials from process environment variables or
from the repository-root .env. It uploads generated media directly to Cloudinary
and then registers only non-secret object identifiers and metadata with FastAPI.
"""
from __future__ import annotations

import os
import re
from pathlib import Path
from typing import Any


class WorkerCloudinaryError(RuntimeError):
    pass


def _read_root_env(project_root: Path) -> dict[str, str]:
    values: dict[str, str] = {}
    env_path = project_root / ".env"
    if not env_path.is_file():
        return values
    for raw_line in env_path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        values[key.strip()] = value.strip().strip('"').strip("'")
    return values


def _safe_part(value: str) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9_-]+", "-", value).strip("-_")
    return cleaned[:100] or "asset"


def resource_type_for(path: Path) -> str:
    suffix = path.suffix.lower()
    if suffix in {".mp4", ".mov", ".mkv", ".avi", ".m4v", ".webm", ".mp3", ".wav"}:
        return "video"
    if suffix in {".jpg", ".jpeg", ".png", ".webp", ".gif", ".bmp"}:
        return "image"
    return "raw"


def make_public_id(
    *,
    analysis_run_id: str,
    asset_type: str,
    file_path: Path,
    resource_type: str,
    folder: str = "border-surveillance",
) -> str:
    """Create a deterministic ID, making retries idempotent for a given run/file."""
    root_folder = "/".join(_safe_part(part) for part in folder.split("/") if part.strip())
    run_part = _safe_part(analysis_run_id)
    asset_part = _safe_part(asset_type)
    file_part = _safe_part(file_path.stem)
    public_id = f"{root_folder}/analysis-runs/{run_part}/{asset_part}/{file_part}"
    # Cloudinary requires the extension to be part of a raw asset's public ID.
    if resource_type == "raw":
        public_id += file_path.suffix.lower()
    return public_id


def upload_local_file(
    file_path: str | Path,
    *,
    public_id: str,
    resource_type: str,
    project_root: str | Path,
    chunk_size: int = 6 * 1024 * 1024,
) -> dict[str, Any]:
    path = Path(file_path).resolve()
    if not path.is_file():
        raise WorkerCloudinaryError(f"Media file does not exist: {path.name}")

    env = _read_root_env(Path(project_root).resolve())
    cloud_name = os.environ.get("CLOUDINARY_CLOUD_NAME", env.get("CLOUDINARY_CLOUD_NAME", "")).strip()
    api_key = os.environ.get("CLOUDINARY_API_KEY", env.get("CLOUDINARY_API_KEY", "")).strip()
    api_secret = os.environ.get("CLOUDINARY_API_SECRET", env.get("CLOUDINARY_API_SECRET", "")).strip()
    if not (cloud_name and api_key and api_secret):
        raise WorkerCloudinaryError(
            "Cloudinary credentials are missing. Configure CLOUDINARY_CLOUD_NAME, "
            "CLOUDINARY_API_KEY and CLOUDINARY_API_SECRET in the worker environment or repository-root .env."
        )

    try:
        import cloudinary
        from cloudinary import uploader
    except ImportError as exc:
        raise WorkerCloudinaryError(
            "Cloudinary SDK is missing in the GPU worker environment. Install border-ai-engine/requirements-cloudinary.txt."
        ) from exc

    cloudinary.config(
        cloud_name=cloud_name,
        api_key=api_key,
        api_secret=api_secret,
        secure=True,
    )
    options = {
        "public_id": public_id,
        "resource_type": resource_type,
        "type": "authenticated",
        "overwrite": True,
        "unique_filename": False,
        "use_filename": False,
        "invalidate": True,
    }
    try:
        if path.stat().st_size >= 95 * 1024 * 1024:
            result = uploader.upload_large(
                str(path), chunk_size=chunk_size, **options
            )
        else:
            result = uploader.upload(str(path), **options)
    except Exception as exc:
        raise WorkerCloudinaryError(
            f"Cloudinary upload failed for {path.name}. Check credentials, API-key permissions and plan limits."
        ) from exc

    if not isinstance(result, dict) or not result.get("public_id"):
        raise WorkerCloudinaryError("Cloudinary did not return a valid uploaded asset.")
    return result
