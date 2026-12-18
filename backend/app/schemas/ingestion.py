from __future__ import annotations

from typing import Any
from pydantic import BaseModel, ConfigDict, Field
from uuid import UUID


class FrameRecordIn(BaseModel):
    """One processed video frame plus its existing detector outputs."""
    model_config = ConfigDict(extra="allow")

    frame_index: int = Field(ge=0)
    timestamp_sec: float = Field(ge=0)
    zone_config_version: int | None = Field(default=None, ge=0)
    tracked_objects: list[dict[str, Any]] = Field(default_factory=list)
    license_plates: list[dict[str, Any]] = Field(default_factory=list)
    faces: list[dict[str, Any]] = Field(default_factory=list)
    temporal_features: dict[str, dict[str, Any]] = Field(default_factory=dict)
    crowd_analysis: list[dict[str, Any]] = Field(default_factory=list)
    vehicle_presence: list[dict[str, Any]] = Field(default_factory=list)


class FrameBatchCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    frames: list[FrameRecordIn] = Field(min_length=1, max_length=100)


class TrackSummaryIn(BaseModel):
    model_config = ConfigDict(extra="allow")

    tracker_track_id: int = Field(ge=0)
    class_name: str = Field(min_length=1, max_length=120)
    source_model: str = Field(default="coco", max_length=80)
    first_seen_frame: int | None = Field(default=None, ge=0)
    last_seen_frame: int | None = Field(default=None, ge=0)
    first_seen_video_ms: int | None = Field(default=None, ge=0)
    last_seen_video_ms: int | None = Field(default=None, ge=0)
    best_registration_number: str | None = Field(default=None, max_length=40)
    best_ocr_confidence: float | None = Field(default=None, ge=0, le=1)
    summary: dict[str, Any] = Field(default_factory=dict)


class TrackSummaryBatchCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    tracks: list[TrackSummaryIn] = Field(default_factory=list, max_length=10000)


class EvidenceLinkCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    media_asset_id: UUID
    evidence_role: str = Field(default="alert_frame", min_length=1, max_length=40)
