from __future__ import annotations

import secrets

from fastapi import Depends, HTTPException, status
from fastapi.security import APIKeyHeader

from app.core.config import API_INTERNAL_KEY

_api_key_header = APIKeyHeader(name="X-API-Key", auto_error=False)


def require_api_key(api_key: str | None = Depends(_api_key_header)) -> None:
    """Protect application routes with a development/internal API key.

    This is service-to-service protection for M9.3. It is not a substitute for
    user authentication, role-based authorization, or per-operator audit
    identity, which will be added before exposing the dashboard to users.
    """
    if not API_INTERNAL_KEY:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="API_INTERNAL_KEY is not configured in the project-root .env file.",
        )
    if not api_key or not secrets.compare_digest(api_key, API_INTERNAL_KEY):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Missing or invalid X-API-Key.",
        )
