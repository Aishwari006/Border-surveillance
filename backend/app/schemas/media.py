from __future__ import annotations

from typing import Any, Literal
from pydantic import BaseModel, ConfigDict, Field


class MediaAssetCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    asset_type: Literal[
        "source_video", "annotated_video", "alert_frame", "event_frame", "event_clip",
        "tracking_jsonl", "events_jsonl", "detection_csv", "summary_json", "anomaly_report", "other"
    ]
    storage_provider: str = Field(default="local", max_length=40)
    storage_key: str = Field(min_length=1)
    original_filename: str | None = Field(default=None, max_length=255)
    content_type: str | None = Field(default=None, max_length=120)
    size_bytes: int | None = Field(default=None, ge=0)
    sha256: str | None = Field(default=None, max_length=64)
    frame_index: int | None = Field(default=None, ge=0)
    video_timestamp_ms: int | None = Field(default=None, ge=0)
    width: int | None = Field(default=None, gt=0)
    height: int | None = Field(default=None, gt=0)
    metadata_json: dict[str, Any] = Field(default_factory=dict)
