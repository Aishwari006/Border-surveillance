from __future__ import annotations

import mimetypes
from pathlib import Path
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import FileResponse
from sqlalchemy.orm import Session

from app.core.storage import RUNS_MEDIA_ROOT, UPLOAD_ROOT, safe_child
from app.db.session import get_db
from app.models import MediaAsset

router = APIRouter(prefix="/media-assets", tags=["media evidence"])


def resolve_media_path(asset: MediaAsset) -> Path:
    """Resolve a media record to a path inside an explicitly mounted storage root."""
    try:
        if asset.storage_provider == "upload_volume":
            path = safe_child(UPLOAD_ROOT, asset.storage_key)
        elif asset.storage_provider == "local":
            key = asset.storage_key.replace("\\", "/")
            if key.startswith("runs/"):
                key = key[5:]
            elif key.startswith("/workspace/runs/"):
                key = key[len("/workspace/runs/"):]
            else:
                raise HTTPException(
                    status_code=404,
                    detail="This local media asset is not available through the configured media mount.",
                )
            path = safe_child(RUNS_MEDIA_ROOT, key)
        else:
            raise HTTPException(
                status_code=501,
                detail=f"Storage provider {asset.storage_provider!r} is not configured for media streaming.",
            )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="Invalid media storage key.") from exc

    if not path.is_file():
        raise HTTPException(status_code=404, detail="Media file is not mounted or no longer exists.")
    return path


def build_media_response(asset: MediaAsset, path: Path, *, download: bool = False) -> FileResponse:
    """Return inline content for browser preview, or attachment for explicit download.

    Starlette's FileResponse advertises byte-range support and handles HTTP Range
    requests, which allows browser video players to seek through large recordings.
    """
    content_type = (asset.content_type or "").strip()
    if not content_type or content_type.lower() == "application/octet-stream":
        guessed_type, _ = mimetypes.guess_type(path.name)
        content_type = guessed_type or content_type or "application/octet-stream"

    # Only the basename is used in Content-Disposition. FileResponse performs
    # the required RFC 5987 encoding for non-ASCII filenames.
    filename = Path(asset.original_filename or path.name).name

    return FileResponse(
        path,
        filename=filename,
        media_type=content_type,
        content_disposition_type="attachment" if download else "inline",
        headers={
            "X-Content-Type-Options": "nosniff",
            "Cache-Control": "private, no-store",
        },
    )


@router.get("/{asset_id}/content")
def get_media_content(
    asset_id: UUID,
    download: bool = Query(default=False, description="Set true to download instead of previewing inline."),
    db: Session = Depends(get_db),
):
    asset = db.get(MediaAsset, asset_id)
    if asset is None:
        raise HTTPException(status_code=404, detail="Media asset not found.")

    path = resolve_media_path(asset)
    return build_media_response(asset, path, download=download)
