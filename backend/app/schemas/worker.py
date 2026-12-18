from __future__ import annotations

from typing import Any, Literal
from uuid import UUID
from pydantic import BaseModel, ConfigDict, Field


class WorkerClaimIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    worker_id: str = Field(min_length=1, max_length=120)


class WorkerHeartbeatIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    worker_id: str = Field(min_length=1, max_length=120)
    name: str = Field(min_length=1, max_length=160)
    status: Literal["idle", "busy", "offline"]
    current_analysis_run_id: UUID | None = None
    device_info: dict[str, Any] = Field(default_factory=dict)
    model_manifest: list[dict[str, Any]] = Field(default_factory=list)
