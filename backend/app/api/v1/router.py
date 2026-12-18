from fastapi import APIRouter

from app.api.v1.endpoints import alerts, analyses, cameras, dashboard, events, frames, model_versions, progress, uploads, worker, media

api_router = APIRouter(prefix="/api/v1")
api_router.include_router(cameras.router)
api_router.include_router(analyses.router)
api_router.include_router(events.router)
api_router.include_router(alerts.router)
api_router.include_router(frames.router)
api_router.include_router(model_versions.router)
api_router.include_router(progress.router)
api_router.include_router(uploads.router)
api_router.include_router(worker.router)
api_router.include_router(dashboard.router)
api_router.include_router(media.router)
