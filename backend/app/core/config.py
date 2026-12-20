from __future__ import annotations

import os
from pathlib import Path

from dotenv import load_dotenv

PROJECT_ROOT = Path(__file__).resolve().parents[3]
load_dotenv(PROJECT_ROOT / ".env")

API_TITLE = os.getenv("API_TITLE", "Border Surveillance API")
API_VERSION = os.getenv("API_VERSION", "1.0.0")
API_INTERNAL_KEY = os.getenv("API_INTERNAL_KEY", "").strip()
API_CORS_ORIGINS = [
    origin.strip()
    for origin in os.getenv("API_CORS_ORIGINS", "http://localhost:5173,http://127.0.0.1:5173").split(",")
    if origin.strip()
]

# Operator accounts are configured only on the backend. Never expose these values
# through VITE_* variables or frontend build-time configuration.
AUTH_USERS = {
    os.getenv(f"AUTH_USER_{index}", "").strip(): os.getenv(f"AUTH_PASSWORD_{index}", "")
    for index in (1, 2)
    if os.getenv(f"AUTH_USER_{index}", "").strip()
    and os.getenv(f"AUTH_PASSWORD_{index}", "")
}
AUTH_SESSION_SECRET = os.getenv("AUTH_SESSION_SECRET", "").strip()
AUTH_SESSION_TTL_SECONDS = max(900, int(os.getenv("AUTH_SESSION_TTL_SECONDS", "43200")))
AUTH_COOKIE_NAME = os.getenv("AUTH_COOKIE_NAME", "border_surveillance_session").strip()
AUTH_COOKIE_SECURE = os.getenv("AUTH_COOKIE_SECURE", "true").strip().lower() in {"1", "true", "yes"}
