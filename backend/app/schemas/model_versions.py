from __future__ import annotations

from typing import Any
from pydantic import BaseModel, ConfigDict, Field


class ModelManifestItem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    model_key: str = Field(min_length=1, max_length=100)
    model_name: str = Field(min_length=1, max_length=180)
    model_version: str = Field(min_length=1, max_length=80)
    model_role: str = Field(min_length=1, max_length=80)
    task: str = Field(min_length=1, max_length=80)
    framework: str = Field(min_length=1, max_length=80)
    weights_filename: str | None = Field(default=None, max_length=255)
    weights_sha256: str | None = Field(default=None, min_length=64, max_length=64)
    source_code_revision: str | None = Field(default=None, max_length=80)
    class_catalog: dict[str, Any] = Field(default_factory=dict)
    inference_config: dict[str, Any] = Field(default_factory=dict)


class AnalysisRunModelManifestCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    models: list[ModelManifestItem] = Field(min_length=1, max_length=20)
