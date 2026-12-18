from __future__ import annotations

from datetime import datetime
from typing import Any, Literal
from uuid import UUID
from pydantic import BaseModel, ConfigDict, Field, field_validator


class AnalysisRunCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    camera_key: str = Field(min_length=1, max_length=64)
    client_run_key: UUID | None = None
    source_video_uri: str = Field(min_length=1)
    source_video_filename: str = Field(min_length=1, max_length=255)
    zone_config_version: int | None = Field(default=None, ge=0)
    trigger_type: str = Field(default="manual", max_length=40)
    source_video_sha256: str | None = Field(default=None, max_length=64)
    source_video_size_bytes: int | None = Field(default=None, ge=0)
    fps: float | None = Field(default=None, gt=0)
    frame_width: int | None = Field(default=None, gt=0)
    frame_height: int | None = Field(default=None, gt=0)
    total_frames: int | None = Field(default=None, ge=0)
    duration_ms: int | None = Field(default=None, ge=0)
    capture_started_at_utc: datetime | None = None
    pipeline_version: str | None = Field(default=None, max_length=80)
    run_config: dict[str, Any] = Field(default_factory=dict)
    model_manifest: list[dict[str, Any]] = Field(default_factory=list)

    @field_validator("capture_started_at_utc")
    @classmethod
    def capture_time_must_be_timezone_aware(cls, value: datetime | None) -> datetime | None:
        if value is not None and value.utcoffset() is None:
            raise ValueError("capture_started_at_utc must include a timezone offset (prefer Z/UTC).")
        return value


class AnalysisRunStatusUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    status: Literal["queued", "running", "completed", "failed", "cancelled"]
    summary: dict[str, Any] | None = None
    error_code: str | None = Field(default=None, max_length=100)
    error_message: str | None = None


class AnomalyAssessmentCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    pipeline_name: str = Field(default="binary_screening_then_14_class_videomae", max_length=120)
    binary_prediction: Literal["NORMAL", "SUSPICIOUS"]
    normal_score: float | None = Field(default=None, ge=0, le=1)
    suspicious_score: float | None = Field(default=None, ge=0, le=1)
    binary_threshold: float | None = Field(default=None, ge=0, le=1)
    sampled_frames: int | None = Field(default=None, ge=0)
    source_total_frames: int | None = Field(default=None, ge=0)
    source_fps: float | None = Field(default=None, gt=0)
    feature_shape: list[int] | None = None
    stage2_status: Literal["completed", "skipped_normal_video"]
    stage2_predicted_category: str | None = Field(default=None, max_length=120)
    stage2_confidence: float | None = Field(default=None, ge=0, le=1)
    stage2_probabilities: dict[str, float] = Field(default_factory=dict)
    stage1_result: dict[str, Any] = Field(default_factory=dict)
    stage2_result: dict[str, Any] | None = None

    @field_validator("stage2_probabilities")
    @classmethod
    def probabilities_must_be_valid(cls, values: dict[str, float]) -> dict[str, float]:
        for label, probability in values.items():
            if not 0.0 <= float(probability) <= 1.0:
                raise ValueError(f"Probability for {label!r} must be between 0 and 1.")
        return values
