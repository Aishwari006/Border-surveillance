from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.db.session import get_db
from app.core.security import require_api_access

router = APIRouter(tags=["health"])


@router.get("/health")
def health():
    return {"status": "ok", "service": "border-surveillance-api"}


@router.get("/health/db")
def database_health(_auth: None = Depends(require_api_access), db: Session = Depends(get_db)):
    try:
        db.execute(text("SELECT 1"))
        return {"status": "ok", "database": "connected"}
    except Exception as exc:
        raise HTTPException(status_code=503, detail="Database connection check failed.") from exc
