from __future__ import annotations

from typing import Any, Literal
from uuid import UUID
from pydantic import BaseModel, ConfigDict, Field, model_validator


class EventIn(BaseModel):
    # Existing engine event dictionaries include extra module-specific fields;
    # preserve them rather than rejecting or silently discarding them.
    model_config = ConfigDict(extra="allow")

    event_id: str | None = Field(default=None, max_length=100)
    source_event_key: str | None = Field(default=None, max_length=100)
    camera_id: str | None = Field(default=None, max_length=64)
    zone_id: str | None = Field(default=None, max_length=64)
    zone_name: str | None = Field(default=None, max_length=160)
    zone_type: str | None = Field(default=None, max_length=20)
    zone_config_version: int | None = Field(default=None, ge=0)
    event_source: str = Field(default="video_pipeline", max_length=80)
    event_type: str = Field(min_length=1, max_length=120)
    severity: Literal["low", "medium", "high", "critical", "info", "unknown"] = "unknown"
    trigger_reason: str | None = None
    class_name: str | None = Field(default=None, max_length=120)
    global_class_id: int | None = Field(default=None, ge=0)
    source_model: str | None = Field(default=None, max_length=80)
    track_id: int | None = Field(default=None, ge=0)
    tracking_mode: str | None = Field(default=None, max_length=40)
    timestamp_sec: float | None = Field(default=None, ge=0)
    frame_index: int | None = Field(default=None, ge=0)
    point_xy: list[float] | None = Field(default=None, min_length=2, max_length=2)
    detection_confidence: float | None = Field(default=None, ge=0, le=1)
    registration_number: str | None = Field(default=None, max_length=40)
    ocr_confidence: float | None = Field(default=None, ge=0, le=1)

    @model_validator(mode="after")
    def require_idempotency_key(self):
        if not (self.source_event_key or self.event_id):
            raise ValueError("Every event must provide event_id or source_event_key for idempotent ingestion.")
        return self


class EventBatchCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    analysis_run_id: UUID
    events: list[EventIn] = Field(min_length=1, max_length=1000)
