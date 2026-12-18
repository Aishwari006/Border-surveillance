from __future__ import annotations

import os
from pathlib import Path

UPLOAD_ROOT = Path(os.getenv("UPLOAD_ROOT", "/app/uploads")).resolve()
RUNS_MEDIA_ROOT = Path(os.getenv("RUNS_MEDIA_ROOT", "/mnt/border-runs")).resolve()
MAX_VIDEO_UPLOAD_BYTES = int(os.getenv("MAX_VIDEO_UPLOAD_BYTES", str(2 * 1024 * 1024 * 1024)))
ALLOWED_VIDEO_EXTENSIONS = {".mp4", ".mov", ".mkv", ".avi", ".m4v"}


def safe_child(root: Path, relative_key: str) -> Path:
    candidate = (root / relative_key).resolve()
    if not candidate.is_relative_to(root.resolve()):
        raise ValueError("Storage key resolves outside the configured storage root.")
    return candidate
