from __future__ import annotations

from typing import Any, Literal
from uuid import UUID
from pydantic import BaseModel, ConfigDict, Field


class AlertCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    analysis_run_id: UUID
    related_event_ids: list[UUID] = Field(min_length=1, max_length=200)
    title: str = Field(min_length=1, max_length=200)
    description: str
    cause: str
    priority: Literal["low", "medium", "high", "critical"]
    deduplication_key: str = Field(min_length=1, max_length=200)
    details: dict[str, Any] = Field(default_factory=dict)
    explanation_version: str | None = Field(default="1.0", max_length=40)
    changed_by: str = Field(default="system", max_length=160)


class AlertStatusUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    status: Literal["acknowledged", "investigating", "resolved", "dismissed", "new"]
    changed_by: str = Field(min_length=1, max_length=160)
    reason: str | None = None
    change_metadata: dict[str, Any] = Field(default_factory=dict)
