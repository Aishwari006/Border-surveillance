from __future__ import annotations

from typing import Any, Literal
from pydantic import BaseModel, ConfigDict, Field
from uuid import UUID


class AnalysisRunStepUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: str = Field(min_length=1, max_length=160)
    description: str = ""
    step_order: int = Field(ge=0, le=1000)
    status: Literal["pending", "queued", "running", "completed", "skipped", "failed"]
    progress_percent: float = Field(default=0, ge=0, le=100)
    current_value: int | None = Field(default=None, ge=0)
    total_value: int | None = Field(default=None, ge=0)
    message: str | None = None
    details: dict[str, Any] = Field(default_factory=dict)
    worker_id: str | None = Field(default=None, max_length=120)


class WorkerHeartbeatIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    worker_id: str = Field(min_length=1, max_length=120)
    name: str = Field(min_length=1, max_length=160)
    status: Literal["idle", "busy", "offline"]
    current_analysis_run_id: UUID | None = None
    device_info: dict[str, Any] = Field(default_factory=dict)
    model_manifest: list[dict[str, Any]] = Field(default_factory=list)


class AnalysisRunMetadataUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    fps: float | None = Field(default=None, gt=0)
    frame_width: int | None = Field(default=None, gt=0)
    frame_height: int | None = Field(default=None, gt=0)
    total_frames: int | None = Field(default=None, ge=0)
    duration_ms: int | None = Field(default=None, ge=0)
    pipeline_version: str | None = Field(default=None, max_length=80)
    run_config: dict[str, Any] | None = None
    model_manifest: list[dict[str, Any]] | None = None
