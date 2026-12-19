"""Cloudinary-backed storage for private Border Surveillance media.

All Cloudinary credentials stay on trusted servers. The browser and GPU worker
only use the existing authenticated FastAPI endpoints; Cloudinary URLs are
signed server-side and proxied so the private delivery URL is not exposed.
"""
from __future__ import annotations

from pathlib import Path
from typing import Any
from urllib.parse import quote


class CloudinaryStorageError(RuntimeError):
    """Raised when Cloudinary storage is unavailable or an operation fails."""


def _configured_sdk():
    import os

    cloud_name = os.getenv("CLOUDINARY_CLOUD_NAME", "").strip()
    api_key = os.getenv("CLOUDINARY_API_KEY", "").strip()
    api_secret = os.getenv("CLOUDINARY_API_SECRET", "").strip()
    if not (cloud_name and api_key and api_secret):
        raise CloudinaryStorageError(
            "Cloudinary is not configured. Set CLOUDINARY_CLOUD_NAME, "
            "CLOUDINARY_API_KEY and CLOUDINARY_API_SECRET on the backend."
        )

    try:
        import cloudinary
        import cloudinary.uploader  # noqa: F401
        import cloudinary.utils  # noqa: F401
    except ImportError as exc:
        raise CloudinaryStorageError(
            "The Cloudinary SDK is missing. Install the backend requirements."
        ) from exc

    cloudinary.config(
        cloud_name=cloud_name,
        api_key=api_key,
        api_secret=api_secret,
        secure=True,
    )
    return cloudinary


def upload_file(
    file_path: str | Path,
    *,
    public_id: str,
    resource_type: str,
    chunk_size: int = 6 * 1024 * 1024,
) -> dict[str, Any]:
    """Upload a local file as an authenticated Cloudinary asset."""
    cloudinary = _configured_sdk()
    from cloudinary import uploader

    path = Path(file_path)
    if not path.is_file():
        raise CloudinaryStorageError(f"Upload file does not exist: {path.name}")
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
        # Cloudinary's regular Upload API is limited to 100 MB per request;
        # upload_large performs chunked uploads for larger assets.
        if path.stat().st_size >= 95 * 1024 * 1024:
            result = uploader.upload_large(
                str(path), chunk_size=chunk_size, **options
            )
        else:
            result = uploader.upload(str(path), **options)
    except Exception as exc:
        raise CloudinaryStorageError(
            f"Cloudinary upload failed for {path.name}. Check the credentials, "
            "API-key permissions and your Cloudinary plan limits."
        ) from exc
    if not isinstance(result, dict) or not result.get("public_id"):
        raise CloudinaryStorageError("Cloudinary did not return a valid uploaded asset.")
    return result


def upload_bytes(
    data: bytes,
    *,
    public_id: str,
    resource_type: str,
    filename: str,
) -> dict[str, Any]:
    """Upload a small in-memory image as an authenticated Cloudinary asset."""
    from io import BytesIO

    _configured_sdk()
    from cloudinary import uploader

    stream = BytesIO(data)
    stream.name = Path(filename).name  # Cloudinary uses this for file metadata.
    try:
        result = uploader.upload(
            stream,
            public_id=public_id,
            resource_type=resource_type,
            type="authenticated",
            overwrite=True,
            unique_filename=False,
            use_filename=False,
            invalidate=True,
        )
    except Exception as exc:
        raise CloudinaryStorageError(
            f"Cloudinary upload failed for {Path(filename).name}. Check the "
            "credentials, API-key permissions and your Cloudinary plan limits."
        ) from exc
    if not isinstance(result, dict) or not result.get("public_id"):
        raise CloudinaryStorageError("Cloudinary did not return a valid uploaded asset.")
    return result


def delete_asset(public_id: str, *, resource_type: str) -> None:
    """Delete an authenticated asset, best-effort for transaction cleanup."""
    _configured_sdk()
    from cloudinary import uploader

    try:
        uploader.destroy(
            public_id,
            resource_type=resource_type,
            type="authenticated",
            invalidate=True,
        )
    except Exception:
        # Do not mask the original database/HTTP error during compensating cleanup.
        return


def cloudinary_metadata(result: dict[str, Any], *, resource_type: str) -> dict[str, Any]:
    """Return the non-secret Cloudinary identifiers required for later delivery."""
    return {
        "resource_type": resource_type,
        "delivery_type": "authenticated",
        "format": result.get("format"),
        "version": result.get("version"),
        "asset_id": result.get("asset_id"),
    }


def _signed_delivery_url(storage_key: str, metadata_json: dict[str, Any]) -> str:
    cloudinary = _configured_sdk()
    from cloudinary import utils

    details = (metadata_json or {}).get("cloudinary") or {}
    resource_type = details.get("resource_type")
    if resource_type not in {"image", "video", "raw"}:
        raise CloudinaryStorageError("Cloudinary asset metadata has an invalid resource type.")
    options: dict[str, Any] = {
        "resource_type": resource_type,
        "type": details.get("delivery_type") or "authenticated",
        "sign_url": True,
        "secure": True,
    }
    if details.get("version") is not None:
        options["version"] = details["version"]
    if resource_type != "raw" and details.get("format"):
        options["format"] = details["format"]

    try:
        generated = utils.cloudinary_url(storage_key, **options)
        url = generated[0] if isinstance(generated, tuple) else generated
    except Exception as exc:
        raise CloudinaryStorageError("Could not generate a signed Cloudinary delivery URL.") from exc
    if not isinstance(url, str) or not url.startswith("https://"):
        raise CloudinaryStorageError("Cloudinary returned an invalid delivery URL.")
    return url


def build_cloudinary_stream_response(
    *,
    storage_key: str,
    metadata_json: dict[str, Any],
    content_type: str | None,
    filename: str | None,
    range_header: str | None = None,
    download: bool = False,
):
    """Proxy an authenticated Cloudinary asset, preserving HTTP byte ranges.

    Keeping this proxy behind FastAPI means a copied media URL still requires a
    valid operator session or the internal worker API key. The Cloudinary signed
    URL itself is never returned to the client.
    """
    try:
        import requests
        from fastapi import HTTPException
        from fastapi.responses import StreamingResponse
    except ImportError as exc:  # pragma: no cover - covered by install requirements
        raise CloudinaryStorageError("Media proxy dependencies are missing.") from exc

    url = _signed_delivery_url(storage_key, metadata_json or {})
    request_headers = {"Accept-Encoding": "identity"}
    if range_header:
        request_headers["Range"] = range_header
    try:
        upstream = requests.get(
            url,
            headers=request_headers,
            stream=True,
            timeout=(15, 180),
            allow_redirects=True,
        )
    except requests.RequestException as exc:
        raise HTTPException(
            status_code=502,
            detail="Cloudinary media storage is temporarily unavailable.",
        ) from exc

    if upstream.status_code not in {200, 206, 416}:
        upstream.close()
        raise HTTPException(
            status_code=502,
            detail="Cloudinary could not deliver this media asset.",
        )

    response_headers: dict[str, str] = {
        "X-Content-Type-Options": "nosniff",
        "Cache-Control": "private, no-store",
        "Accept-Ranges": upstream.headers.get("Accept-Ranges", "bytes"),
    }
    for name in ("Content-Length", "Content-Range"):
        value = upstream.headers.get(name)
        if value:
            response_headers[name] = value

    safe_filename = Path(filename or "media").name
    disposition = "attachment" if download else "inline"
    response_headers["Content-Disposition"] = (
        f"{disposition}; filename*=UTF-8''{quote(safe_filename)}"
    )
    media_type = content_type or upstream.headers.get("Content-Type") or "application/octet-stream"

    def stream_chunks():
        try:
            for chunk in upstream.iter_content(chunk_size=64 * 1024):
                if chunk:
                    yield chunk
        finally:
            upstream.close()

    return StreamingResponse(
        stream_chunks(),
        status_code=upstream.status_code,
        media_type=media_type,
        headers=response_headers,
    )
