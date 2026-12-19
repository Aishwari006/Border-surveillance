from __future__ import annotations

from fastapi import Depends, FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.v1.router import api_router
from app.api.v1.endpoints.auth import router as auth_router
from app.core.config import API_CORS_ORIGINS, API_TITLE, API_VERSION
from app.core.security import require_api_key
from app.api.v1.endpoints.health import router as health_router

app = FastAPI(
    title=API_TITLE,
    version=API_VERSION,
    description=(
        "Backend API for the Border Surveillance Intelligence Platform. "
        "M9.4 adds authenticated batched AI-engine persistence for detections, tracks, "
        "temporal observations, occupancy, events, alerts, model provenance and evidence metadata."
    ),
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=API_CORS_ORIGINS,
    allow_credentials=True,
    allow_methods=["GET", "POST", "PATCH", "PUT", "DELETE", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type", "X-API-Key"],
)

# Health checks are intentionally available without an application API key.
app.include_router(health_router)
# Login/session endpoints are deliberately outside the protected application router.
app.include_router(auth_router)
# Dashboard requests require a signed operator session. Trusted internal services
# may continue using the existing API_INTERNAL_KEY.
app.include_router(api_router, dependencies=[Depends(require_api_key)])
