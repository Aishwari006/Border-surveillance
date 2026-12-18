from __future__ import annotations

from sqlalchemy import Engine, create_engine
from sqlalchemy.orm import Session, sessionmaker

from .config import get_database_url


def build_engine(database_url: str | None = None) -> Engine:
    """Create a synchronous engine using the restricted runtime DB role."""
    url = database_url or get_database_url("runtime")
    return create_engine(
        url,
        pool_pre_ping=True,
        pool_size=10,
        max_overflow=20,
        pool_timeout=30,
        pool_recycle=1800,
    )


engine = build_engine()
SessionLocal = sessionmaker(
    bind=engine,
    class_=Session,
    autoflush=False,
    expire_on_commit=False,
)


def get_db():
    """FastAPI-compatible generator; API routes will use this in M9.3."""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
