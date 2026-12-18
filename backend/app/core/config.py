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
