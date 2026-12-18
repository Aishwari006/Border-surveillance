from __future__ import annotations

import math
from typing import Any, Literal
from pydantic import BaseModel, ConfigDict, Field, field_validator


class CameraCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    camera_key: str = Field(min_length=1, max_length=64, pattern=r"^[A-Za-z0-9_-]+$")
    name: str = Field(min_length=1, max_length=160)
    location: str = Field(default="", max_length=255)
    description: str = ""
    frame_width: int | None = Field(default=None, gt=0)
    frame_height: int | None = Field(default=None, gt=0)
    fps: float | None = Field(default=None, gt=0)
    enabled: bool = True
    stream_endpoint: str | None = None  # Must not contain embedded credentials.
    stream_secret_ref: str | None = Field(default=None, max_length=255)
    extra_metadata: dict[str, Any] = Field(default_factory=dict)

    @field_validator("stream_endpoint")
    @classmethod
    def reject_embedded_stream_credentials(cls, value: str | None) -> str | None:
        if value and "@" in value.split("://", 1)[-1].split("/", 1)[0]:
            raise ValueError("Do not store stream usernames/passwords in stream_endpoint; use stream_secret_ref.")
        return value


class CameraUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str | None = Field(default=None, min_length=1, max_length=160)
    location: str | None = Field(default=None, max_length=255)
    description: str | None = None
    frame_width: int | None = Field(default=None, gt=0)
    frame_height: int | None = Field(default=None, gt=0)
    fps: float | None = Field(default=None, gt=0)
    enabled: bool | None = None
    stream_endpoint: str | None = None
    stream_secret_ref: str | None = Field(default=None, max_length=255)
    extra_metadata: dict[str, Any] | None = None


class ZoneSnapshot(BaseModel):
    model_config = ConfigDict(extra="allow")

    zone_id: str = Field(min_length=1, max_length=64)
    name: str = Field(min_length=1, max_length=160)
    zone_type: Literal["restricted", "monitored", "permitted"]
    polygon_normalized: list[list[float]] = Field(min_length=3)
    monitored_classes: list[dict[str, Any]] = Field(default_factory=list)
    monitored_global_class_ids: list[int] = Field(default_factory=list)
    enabled: bool = True

    @field_validator("polygon_normalized")
    @classmethod
    def validate_polygon(cls, points: list[list[float]]) -> list[list[float]]:
        if len(points) < 3:
            raise ValueError("A zone polygon needs at least three points.")
        normalized: list[list[float]] = []
        for point in points:
            if len(point) != 2:
                raise ValueError("Each polygon point must be [x, y].")
            x, y = float(point[0]), float(point[1])
            if not math.isfinite(x) or not math.isfinite(y):
                raise ValueError("Zone coordinates must be finite numbers.")
            if not (0.0 <= x <= 1.0 and 0.0 <= y <= 1.0):
                raise ValueError("Zone coordinates must be normalized to [0, 1].")
            normalized.append([round(x, 8), round(y, 8)])
        area_twice = sum(
            point[0] * normalized[(index + 1) % len(normalized)][1]
            - normalized[(index + 1) % len(normalized)][0] * point[1]
            for index, point in enumerate(normalized)
        )
        if abs(area_twice) < 1e-8:
            raise ValueError("The polygon has zero area; draw a larger polygon.")
        return normalized


class ZoneConfigSnapshotCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    config_version: int = Field(ge=0)
    schema_version: int = Field(default=2, ge=1)
    class_catalog_version: int = Field(default=1, ge=1)
    coordinate_space: Literal["normalized_0_1"] = "normalized_0_1"
    zones: list[ZoneSnapshot] = Field(default_factory=list)
    created_by: str | None = Field(default=None, max_length=160)
