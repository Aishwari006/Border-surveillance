from __future__ import annotations

import base64
import hashlib
import hmac
import json
import secrets
import time

from fastapi import Depends, HTTPException, Request, status
from fastapi.security import APIKeyHeader

from app.core.config import (
    API_INTERNAL_KEY,
    AUTH_COOKIE_NAME,
    AUTH_SESSION_SECRET,
    AUTH_SESSION_TTL_SECONDS,
    AUTH_USERS,
)

_api_key_header = APIKeyHeader(name="X-API-Key", auto_error=False)


def _b64encode(value: bytes) -> str:
    return base64.urlsafe_b64encode(value).rstrip(b"=").decode("ascii")


def _b64decode(value: str) -> bytes:
    return base64.urlsafe_b64decode(value + "=" * (-len(value) % 4))


def create_session_token(username: str) -> str:
    if not AUTH_SESSION_SECRET:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="AUTH_SESSION_SECRET is not configured on the backend.",
        )
    payload = _b64encode(json.dumps(
        {"sub": username, "exp": int(time.time()) + AUTH_SESSION_TTL_SECONDS},
        separators=(",", ":"),
    ).encode("utf-8"))
    signature = hmac.new(AUTH_SESSION_SECRET.encode("utf-8"), payload.encode("ascii"), hashlib.sha256).digest()
    return f"{payload}.{_b64encode(signature)}"


def verify_session_token(token: str | None) -> str | None:
    if not token or not AUTH_SESSION_SECRET:
        return None
    try:
        payload, supplied_signature = token.split(".", 1)
        expected = hmac.new(
            AUTH_SESSION_SECRET.encode("utf-8"), payload.encode("ascii"), hashlib.sha256
        ).digest()
        if not hmac.compare_digest(expected, _b64decode(supplied_signature)):
            return None
        data = json.loads(_b64decode(payload))
        username = data.get("sub")
        if not isinstance(username, str) or int(data.get("exp", 0)) <= int(time.time()):
            return None
        if username not in AUTH_USERS:
            return None
        return username
    except (ValueError, TypeError, KeyError, json.JSONDecodeError):
        return None


def authenticate_credentials(username: str, password: str) -> bool:
    # Compare against every configured account without revealing which check failed.
    matched = False
    for configured_username, configured_password in AUTH_USERS.items():
        username_match = secrets.compare_digest(username.encode('utf-8'), configured_username.encode('utf-8'))
        password_match = secrets.compare_digest(password.encode('utf-8'), configured_password.encode('utf-8'))
        matched = matched or (username_match and password_match)
    return matched


def require_api_access(
    request: Request,
    api_key: str | None = Depends(_api_key_header),
) -> None:
    """Allow a signed browser session or the existing trusted internal API key."""
    if api_key and API_INTERNAL_KEY and secrets.compare_digest(api_key, API_INTERNAL_KEY):
        return
    username = verify_session_token(request.cookies.get(AUTH_COOKIE_NAME))
    if username:
        return
    raise HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Authentication required. Please log in.",
    )


# Backwards-compatible name for any existing imports.
require_api_key = require_api_access
