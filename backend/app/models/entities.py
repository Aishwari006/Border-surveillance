from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    DateTime,
    Float,
    ForeignKey,
    Identity,
    Index,
    Integer,
    JSON,
    String,
    Text,
    UniqueConstraint,
    Uuid,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .base import Base

# PostgreSQL uses JSONB; the generic JSON fallback keeps model metadata
# importable for lightweight unit tests that do not connect to PostgreSQL.
JSON_VALUE = JSON().with_variant(JSONB, "postgresql")


def _uuid() -> uuid.UUID:
    return uuid.uuid4()


class TimestampMixin:
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class UpdatedTimestampMixin:
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now()
    )


class Camera(UpdatedTimestampMixin, Base):
    __tablename__ = "cameras"
    __table_args__ = (
        CheckConstraint("frame_width IS NULL OR frame_width > 0", name="frame_width_positive"),
        CheckConstraint("frame_height IS NULL OR frame_height > 0", name="frame_height_positive"),
        CheckConstraint("fps IS NULL OR fps > 0", name="fps_positive"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=_uuid)
    camera_key: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    name: Mapped[str] = mapped_column(String(160), nullable=False)
    location: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    description: Mapped[str] = mapped_column(Text, nullable=False, default="")
    frame_width: Mapped[int | None] = mapped_column(Integer)
    frame_height: Mapped[int | None] = mapped_column(Integer)
    fps: Mapped[float | None] = mapped_column(Float)
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, server_default=text("true"))
    # Store a credential-free endpoint; put passwords in a secret manager.
    stream_endpoint: Mapped[str | None] = mapped_column(Text)
    stream_secret_ref: Mapped[str | None] = mapped_column(String(255))
    extra_metadata: Mapped[dict[str, Any]] = mapped_column(JSON_VALUE, nullable=False, default=dict)

    zones: Mapped[list["Zone"]] = relationship(back_populates="camera")
    analysis_runs: Mapped[list["AnalysisRun"]] = relationship(back_populates="camera")


class ZoneConfigVersion(TimestampMixin, Base):
    __tablename__ = "zone_config_versions"
    __table_args__ = (
        UniqueConstraint("camera_id", "config_version", name="uq_zone_config_camera_version"),
        CheckConstraint("config_version >= 0", name="config_version_nonnegative"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=_uuid)
    camera_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("cameras.id", ondelete="RESTRICT"), nullable=False
    )
    config_version: Mapped[int] = mapped_column(Integer, nullable=False)
    schema_version: Mapped[int] = mapped_column(Integer, nullable=False, default=2)
    class_catalog_version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    coordinate_space: Mapped[str] = mapped_column(String(40), nullable=False, default="normalized_0_1")
    config_payload: Mapped[dict[str, Any]] = mapped_column(JSON_VALUE, nullable=False)
    created_by: Mapped[str | None] = mapped_column(String(160))

    analysis_runs: Mapped[list["AnalysisRun"]] = relationship(back_populates="zone_config_version")


class Zone(UpdatedTimestampMixin, Base):
    __tablename__ = "zones"
    __table_args__ = (
        UniqueConstraint("camera_id", "zone_key", name="uq_zones_camera_zone_key"),
        CheckConstraint("zone_type IN ('restricted', 'monitored', 'permitted')", name="zone_type_valid"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=_uuid)
    camera_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("cameras.id", ondelete="RESTRICT"), nullable=False
    )
    zone_key: Mapped[str] = mapped_column(String(64), nullable=False)
    name: Mapped[str] = mapped_column(String(160), nullable=False)
    zone_type: Mapped[str] = mapped_column(String(20), nullable=False)
    polygon_normalized: Mapped[list[list[float]]] = mapped_column(JSON_VALUE, nullable=False)
    monitored_classes: Mapped[list[dict[str, Any]]] = mapped_column(JSON_VALUE, nullable=False, default=list)
    monitored_global_class_ids: Mapped[list[int]] = mapped_column(JSON_VALUE, nullable=False, default=list)
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, server_default=text("true"))
    current_config_version: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")

    camera: Mapped[Camera] = relationship(back_populates="zones")


class CameraCalibrationAsset(TimestampMixin, Base):
    """Versioned reference frame used to define normalized camera zones."""
    __tablename__ = "camera_calibration_assets"
    __table_args__ = (
        UniqueConstraint("camera_id", "calibration_version", name="uq_camera_calibration_version"),
        CheckConstraint("calibration_version >= 1", name="calibration_version_positive"),
        CheckConstraint("frame_width > 0 AND frame_height > 0", name="calibration_dimensions_positive"),
        CheckConstraint("size_bytes > 0", name="calibration_size_positive"),
        Index("ix_camera_calibration_camera_created", "camera_id", "created_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=_uuid)
    camera_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("cameras.id", ondelete="RESTRICT"), nullable=False
    )
    calibration_version: Mapped[int] = mapped_column(Integer, nullable=False)
    storage_provider: Mapped[str] = mapped_column(String(40), nullable=False, default="upload_volume")
    storage_key: Mapped[str] = mapped_column(Text, nullable=False)
    original_filename: Mapped[str] = mapped_column(String(255), nullable=False)
    content_type: Mapped[str] = mapped_column(String(100), nullable=False)
    size_bytes: Mapped[BigInteger] = mapped_column(BigInteger, nullable=False)
    sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    frame_width: Mapped[int] = mapped_column(Integer, nullable=False)
    frame_height: Mapped[int] = mapped_column(Integer, nullable=False)
    fps: Mapped[float | None] = mapped_column(Float)
    frame_index: Mapped[int | None] = mapped_column(BigInteger)
    frame_time_ms: Mapped[int | None] = mapped_column(BigInteger)
    metadata_json: Mapped[dict[str, Any]] = mapped_column(JSON_VALUE, nullable=False, default=dict)


class ModelVersion(TimestampMixin, Base):
    __tablename__ = "model_versions"
    __table_args__ = (
        UniqueConstraint("model_key", "model_version", name="uq_model_versions_key_version"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=_uuid)
    model_key: Mapped[str] = mapped_column(String(100), nullable=False)
    model_name: Mapped[str] = mapped_column(String(180), nullable=False)
    model_version: Mapped[str] = mapped_column(String(80), nullable=False)
    task: Mapped[str] = mapped_column(String(80), nullable=False)
    framework: Mapped[str] = mapped_column(String(80), nullable=False, default="")
    weights_filename: Mapped[str | None] = mapped_column(String(255))
    weights_sha256: Mapped[str | None] = mapped_column(String(64), index=True)
    source_code_revision: Mapped[str | None] = mapped_column(String(80))
    class_catalog: Mapped[dict[str, Any]] = mapped_column(JSON_VALUE, nullable=False, default=dict)
    inference_config: Mapped[dict[str, Any]] = mapped_column(JSON_VALUE, nullable=False, default=dict)
    active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, server_default=text("true"))


class AnalysisRun(UpdatedTimestampMixin, Base):
    __tablename__ = "analysis_runs"
    __table_args__ = (
        CheckConstraint(
            "status IN ('queued', 'running', 'completed', 'failed', 'cancelled')",
            name="analysis_status_valid",
        ),
        CheckConstraint("total_frames IS NULL OR total_frames >= 0", name="total_frames_nonnegative"),
        CheckConstraint("fps IS NULL OR fps > 0", name="fps_positive"),
        Index("ix_analysis_runs_camera_created", "camera_id", "created_at"),
        Index("ix_analysis_runs_status_created", "status", "created_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=_uuid)
    client_run_key: Mapped[uuid.UUID | None] = mapped_column(Uuid(as_uuid=True), unique=True)
    camera_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("cameras.id", ondelete="RESTRICT"), nullable=False
    )
    zone_config_version_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("zone_config_versions.id", ondelete="SET NULL")
    )
    camera_calibration_asset_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("camera_calibration_assets.id", ondelete="SET NULL", name="fk_analysis_runs_calibration_asset"), index=True
    )
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="queued", server_default="queued")
    trigger_type: Mapped[str] = mapped_column(String(40), nullable=False, default="manual")
    source_video_uri: Mapped[str] = mapped_column(Text, nullable=False)
    source_video_filename: Mapped[str] = mapped_column(String(255), nullable=False)
    source_video_sha256: Mapped[str | None] = mapped_column(String(64), index=True)
    source_video_size_bytes: Mapped[int | None] = mapped_column(BigInteger)
    fps: Mapped[float | None] = mapped_column(Float)
    frame_width: Mapped[int | None] = mapped_column(Integer)
    frame_height: Mapped[int | None] = mapped_column(Integer)
    total_frames: Mapped[int | None] = mapped_column(BigInteger)
    duration_ms: Mapped[int | None] = mapped_column(BigInteger)
    # Nullable unless the source video has a trustworthy absolute capture time.
    capture_started_at_utc: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    processing_started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    processing_completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    processing_duration_ms: Mapped[int | None] = mapped_column(BigInteger)
    pipeline_version: Mapped[str | None] = mapped_column(String(80))
    run_config: Mapped[dict[str, Any]] = mapped_column(JSON_VALUE, nullable=False, default=dict)
    model_manifest: Mapped[list[dict[str, Any]]] = mapped_column(JSON_VALUE, nullable=False, default=list)
    summary: Mapped[dict[str, Any]] = mapped_column(JSON_VALUE, nullable=False, default=dict)
    error_code: Mapped[str | None] = mapped_column(String(100))
    error_message: Mapped[str | None] = mapped_column(Text)
    worker_id: Mapped[str | None] = mapped_column(String(120))
    worker_heartbeat_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    camera: Mapped[Camera] = relationship(back_populates="analysis_runs")
    zone_config_version: Mapped[ZoneConfigVersion | None] = relationship(back_populates="analysis_runs")
    camera_calibration_asset: Mapped[CameraCalibrationAsset | None] = relationship()
    media_assets: Mapped[list["MediaAsset"]] = relationship(back_populates="analysis_run")
    tracks: Mapped[list["Track"]] = relationship(back_populates="analysis_run")
    events: Mapped[list["Event"]] = relationship(back_populates="analysis_run")
    alerts: Mapped[list["Alert"]] = relationship(back_populates="analysis_run")


class AnalysisRunModel(Base):
    __tablename__ = "analysis_run_models"
    analysis_run_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("analysis_runs.id", ondelete="CASCADE"), primary_key=True
    )
    model_version_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("model_versions.id", ondelete="RESTRICT"), primary_key=True
    )
    model_role: Mapped[str] = mapped_column(String(80), primary_key=True)
    settings_snapshot: Mapped[dict[str, Any]] = mapped_column(JSON_VALUE, nullable=False, default=dict)


class MediaAsset(TimestampMixin, Base):
    __tablename__ = "media_assets"
    __table_args__ = (
        CheckConstraint(
            "asset_type IN ('source_video', 'annotated_video', 'alert_frame', 'event_frame', 'event_clip', 'tracking_jsonl', 'events_jsonl', 'detection_csv', 'summary_json', 'anomaly_report', 'other')",
            name="asset_type_valid",
        ),
        CheckConstraint("size_bytes IS NULL OR size_bytes >= 0", name="size_nonnegative"),
        Index("ix_media_assets_run_type", "analysis_run_id", "asset_type"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=_uuid)
    analysis_run_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("analysis_runs.id", ondelete="SET NULL")
    )
    camera_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("cameras.id", ondelete="SET NULL")
    )
    asset_type: Mapped[str] = mapped_column(String(40), nullable=False)
    storage_provider: Mapped[str] = mapped_column(String(40), nullable=False, default="local")
    storage_key: Mapped[str] = mapped_column(Text, nullable=False)
    original_filename: Mapped[str | None] = mapped_column(String(255))
    content_type: Mapped[str | None] = mapped_column(String(120))
    size_bytes: Mapped[int | None] = mapped_column(BigInteger)
    sha256: Mapped[str | None] = mapped_column(String(64), index=True)
    frame_index: Mapped[int | None] = mapped_column(BigInteger)
    video_timestamp_ms: Mapped[int | None] = mapped_column(BigInteger)
    width: Mapped[int | None] = mapped_column(Integer)
    height: Mapped[int | None] = mapped_column(Integer)
    metadata_json: Mapped[dict[str, Any]] = mapped_column(JSON_VALUE, nullable=False, default=dict)

    analysis_run: Mapped[AnalysisRun | None] = relationship(back_populates="media_assets")


class Track(Base):
    __tablename__ = "tracks"
    __table_args__ = (
        UniqueConstraint(
            "analysis_run_id", "source_model", "global_class_id", "tracker_track_id",
            name="uq_tracks_run_model_class_tracker_id",
        ),
        Index("ix_tracks_run_class", "analysis_run_id", "class_name"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=_uuid)
    analysis_run_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("analysis_runs.id", ondelete="CASCADE"), nullable=False
    )
    tracker_track_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    global_class_id: Mapped[int] = mapped_column(Integer, nullable=False)
    class_name: Mapped[str] = mapped_column(String(120), nullable=False)
    source_model: Mapped[str] = mapped_column(String(80), nullable=False)
    tracking_mode: Mapped[str] = mapped_column(String(40), nullable=False, default="bytetrack")
    first_seen_frame: Mapped[int | None] = mapped_column(BigInteger)
    last_seen_frame: Mapped[int | None] = mapped_column(BigInteger)
    first_seen_video_ms: Mapped[int | None] = mapped_column(BigInteger)
    last_seen_video_ms: Mapped[int | None] = mapped_column(BigInteger)
    best_registration_number: Mapped[str | None] = mapped_column(String(40))
    best_ocr_confidence: Mapped[float | None] = mapped_column(Float)
    summary: Mapped[dict[str, Any]] = mapped_column(JSON_VALUE, nullable=False, default=dict)
    analysis_run: Mapped[AnalysisRun] = relationship(back_populates="tracks")


class Detection(Base):
    __tablename__ = "detections"
    __table_args__ = (
        UniqueConstraint("analysis_run_id", "source_record_key", name="uq_detections_run_source_record"),
        CheckConstraint("frame_index >= 0", name="frame_index_nonnegative"),
        CheckConstraint("video_timestamp_ms >= 0", name="video_timestamp_nonnegative"),
        CheckConstraint("global_class_id >= 0", name="global_class_id_nonnegative"),
        CheckConstraint("confidence >= 0 AND confidence <= 1", name="confidence_range"),
        CheckConstraint("x2 >= x1 AND y2 >= y1", name="bbox_order_valid"),
        Index("ix_detections_run_frame", "analysis_run_id", "frame_index"),
        Index("ix_detections_run_class", "analysis_run_id", "global_class_id"),
        Index("ix_detections_track_frame", "track_id", "frame_index"),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    analysis_run_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("analysis_runs.id", ondelete="CASCADE"), nullable=False
    )
    source_record_key: Mapped[str | None] = mapped_column(String(160))
    track_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("tracks.id", ondelete="SET NULL")
    )
    associated_vehicle_track_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("tracks.id", ondelete="SET NULL")
    )
    frame_index: Mapped[int] = mapped_column(BigInteger, nullable=False)
    video_timestamp_ms: Mapped[int] = mapped_column(BigInteger, nullable=False)
    class_name: Mapped[str] = mapped_column(String(120), nullable=False)
    global_class_id: Mapped[int] = mapped_column(Integer, nullable=False)
    model_class_id: Mapped[int | None] = mapped_column(Integer)
    source_model: Mapped[str] = mapped_column(String(80), nullable=False)
    confidence: Mapped[float] = mapped_column(Float, nullable=False)
    x1: Mapped[float] = mapped_column(Float, nullable=False)
    y1: Mapped[float] = mapped_column(Float, nullable=False)
    x2: Mapped[float] = mapped_column(Float, nullable=False)
    y2: Mapped[float] = mapped_column(Float, nullable=False)
    point_x: Mapped[float | None] = mapped_column(Float)
    point_y: Mapped[float | None] = mapped_column(Float)
    source_track_id: Mapped[int | None] = mapped_column(BigInteger)
    registration_number: Mapped[str | None] = mapped_column(String(40))
    ocr_confidence: Mapped[float | None] = mapped_column(Float)
    raw_payload: Mapped[dict[str, Any]] = mapped_column(JSON_VALUE, nullable=False, default=dict)


class TrackObservation(Base):
    __tablename__ = "track_observations"
    __table_args__ = (
        UniqueConstraint("track_id", "frame_index", name="uq_track_observation_track_frame"),
        CheckConstraint("frame_index >= 0", name="frame_index_nonnegative"),
        Index("ix_track_observations_run_frame", "analysis_run_id", "frame_index"),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    analysis_run_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("analysis_runs.id", ondelete="CASCADE"), nullable=False
    )
    track_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("tracks.id", ondelete="CASCADE"), nullable=False
    )
    frame_index: Mapped[int] = mapped_column(BigInteger, nullable=False)
    video_timestamp_ms: Mapped[int] = mapped_column(BigInteger, nullable=False)
    bbox: Mapped[list[float] | None] = mapped_column(JSON_VALUE)
    center_x: Mapped[float | None] = mapped_column(Float)
    center_y: Mapped[float | None] = mapped_column(Float)
    footpoint_x: Mapped[float | None] = mapped_column(Float)
    footpoint_y: Mapped[float | None] = mapped_column(Float)
    instantaneous_speed_px_per_sec: Mapped[float | None] = mapped_column(Float)
    average_speed_px_per_sec: Mapped[float | None] = mapped_column(Float)
    speed_variance: Mapped[float | None] = mapped_column(Float)
    trajectory_length_px: Mapped[float | None] = mapped_column(Float)
    heading_degrees: Mapped[float | None] = mapped_column(Float)
    direction_changes: Mapped[int | None] = mapped_column(Integer)
    stationary_duration_seconds: Mapped[float | None] = mapped_column(Float)
    motion_features: Mapped[dict[str, Any]] = mapped_column(JSON_VALUE, nullable=False, default=dict)


class ZoneOccupancySnapshot(Base):
    __tablename__ = "zone_occupancy_snapshots"
    __table_args__ = (
        UniqueConstraint("analysis_run_id", "zone_key", "frame_index", name="uq_zone_occupancy_run_zone_frame"),
        CheckConstraint("frame_index >= 0", name="frame_index_nonnegative"),
        CheckConstraint("person_count >= 0 AND vehicle_count >= 0", name="occupancy_counts_nonnegative"),
        Index("ix_zone_occupancy_run_timestamp", "analysis_run_id", "video_timestamp_ms"),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    analysis_run_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("analysis_runs.id", ondelete="CASCADE"), nullable=False
    )
    zone_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("zones.id", ondelete="SET NULL")
    )
    zone_key: Mapped[str] = mapped_column(String(64), nullable=False)
    zone_name_snapshot: Mapped[str] = mapped_column(String(160), nullable=False)
    zone_type_snapshot: Mapped[str] = mapped_column(String(20), nullable=False)
    config_version: Mapped[int | None] = mapped_column(Integer)
    frame_index: Mapped[int] = mapped_column(BigInteger, nullable=False)
    video_timestamp_ms: Mapped[int] = mapped_column(BigInteger, nullable=False)
    person_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    vehicle_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    occupied: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    person_track_ids: Mapped[list[int]] = mapped_column(JSON_VALUE, nullable=False, default=list)
    vehicles: Mapped[list[dict[str, Any]]] = mapped_column(JSON_VALUE, nullable=False, default=list)
    metrics: Mapped[dict[str, Any]] = mapped_column(JSON_VALUE, nullable=False, default=dict)


class Event(TimestampMixin, Base):
    __tablename__ = "events"
    __table_args__ = (
        UniqueConstraint("analysis_run_id", "source_event_key", name="uq_events_run_source_event"),
        CheckConstraint("severity IN ('low', 'medium', 'high', 'critical', 'info', 'unknown')", name="severity_valid"),
        CheckConstraint("frame_index IS NULL OR frame_index >= 0", name="frame_index_nonnegative"),
        CheckConstraint("video_timestamp_ms IS NULL OR video_timestamp_ms >= 0", name="video_timestamp_nonnegative"),
        Index("ix_events_camera_created", "camera_id", "created_at"),
        Index("ix_events_run_frame", "analysis_run_id", "frame_index"),
        Index("ix_events_type_severity", "event_type", "severity"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=_uuid)
    analysis_run_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("analysis_runs.id", ondelete="CASCADE"), nullable=False
    )
    camera_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("cameras.id", ondelete="RESTRICT"), nullable=False
    )
    zone_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("zones.id", ondelete="SET NULL")
    )
    track_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("tracks.id", ondelete="SET NULL")
    )
    zone_config_version_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("zone_config_versions.id", ondelete="SET NULL")
    )
    zone_key_snapshot: Mapped[str | None] = mapped_column(String(64))
    zone_name_snapshot: Mapped[str | None] = mapped_column(String(160))
    zone_type_snapshot: Mapped[str | None] = mapped_column(String(20))
    zone_config_version: Mapped[int | None] = mapped_column(Integer)
    source_event_key: Mapped[str | None] = mapped_column(String(100))
    event_source: Mapped[str] = mapped_column(String(80), nullable=False)
    event_type: Mapped[str] = mapped_column(String(120), nullable=False)
    severity: Mapped[str] = mapped_column(String(20), nullable=False, default="unknown")
    trigger_reason: Mapped[str | None] = mapped_column(Text)
    class_name: Mapped[str | None] = mapped_column(String(120))
    global_class_id: Mapped[int | None] = mapped_column(Integer)
    source_model: Mapped[str | None] = mapped_column(String(80))
    source_track_id: Mapped[int | None] = mapped_column(BigInteger)
    frame_index: Mapped[int | None] = mapped_column(BigInteger)
    frame_number: Mapped[int | None] = mapped_column(BigInteger)
    video_timestamp_ms: Mapped[int | None] = mapped_column(BigInteger)
    # Only populate when a trusted absolute capture timestamp is available.
    occurred_at_utc: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    point_x: Mapped[float | None] = mapped_column(Float)
    point_y: Mapped[float | None] = mapped_column(Float)
    detection_confidence: Mapped[float | None] = mapped_column(Float)
    registration_number: Mapped[str | None] = mapped_column(String(40))
    ocr_confidence: Mapped[float | None] = mapped_column(Float)
    details: Mapped[dict[str, Any]] = mapped_column(JSON_VALUE, nullable=False, default=dict)
    original_payload: Mapped[dict[str, Any]] = mapped_column(JSON_VALUE, nullable=False, default=dict)

    analysis_run: Mapped[AnalysisRun] = relationship(back_populates="events")


class AnomalyAssessment(TimestampMixin, Base):
    __tablename__ = "anomaly_assessments"
    __table_args__ = (
        CheckConstraint("binary_prediction IN ('NORMAL', 'SUSPICIOUS')", name="binary_prediction_valid"),
        CheckConstraint("normal_score IS NULL OR (normal_score >= 0 AND normal_score <= 1)", name="normal_score_range"),
        CheckConstraint("suspicious_score IS NULL OR (suspicious_score >= 0 AND suspicious_score <= 1)", name="suspicious_score_range"),
        CheckConstraint("binary_threshold IS NULL OR (binary_threshold >= 0 AND binary_threshold <= 1)", name="binary_threshold_range"),
        CheckConstraint("stage2_confidence IS NULL OR (stage2_confidence >= 0 AND stage2_confidence <= 1)", name="stage2_confidence_range"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=_uuid)
    analysis_run_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("analysis_runs.id", ondelete="CASCADE"), nullable=False, unique=True
    )
    pipeline_name: Mapped[str] = mapped_column(String(120), nullable=False)
    binary_prediction: Mapped[str] = mapped_column(String(30), nullable=False)
    normal_score: Mapped[float | None] = mapped_column(Float)
    suspicious_score: Mapped[float | None] = mapped_column(Float)
    binary_threshold: Mapped[float | None] = mapped_column(Float)
    sampled_frames: Mapped[int | None] = mapped_column(Integer)
    source_total_frames: Mapped[int | None] = mapped_column(BigInteger)
    source_fps: Mapped[float | None] = mapped_column(Float)
    feature_shape: Mapped[list[int] | None] = mapped_column(JSON_VALUE)
    stage2_status: Mapped[str] = mapped_column(String(40), nullable=False)
    stage2_predicted_category: Mapped[str | None] = mapped_column(String(120))
    stage2_confidence: Mapped[float | None] = mapped_column(Float)
    stage2_probabilities: Mapped[dict[str, float]] = mapped_column(JSON_VALUE, nullable=False, default=dict)
    stage1_result: Mapped[dict[str, Any]] = mapped_column(JSON_VALUE, nullable=False, default=dict)
    stage2_result: Mapped[dict[str, Any] | None] = mapped_column(JSON_VALUE)


class Alert(UpdatedTimestampMixin, Base):
    __tablename__ = "alerts"
    __table_args__ = (
        CheckConstraint("priority IN ('low', 'medium', 'high', 'critical')", name="priority_valid"),
        CheckConstraint(
            "status IN ('new', 'acknowledged', 'investigating', 'resolved', 'dismissed')",
            name="status_valid",
        ),
        Index("ix_alerts_camera_status", "camera_id", "status"),
        Index("ix_alerts_priority_status", "priority", "status"),
        Index(
            "uq_alerts_active_camera_dedup_key",
            "camera_id",
            "deduplication_key",
            unique=True,
            postgresql_where=text("status IN ('new', 'acknowledged', 'investigating')"),
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=_uuid)
    analysis_run_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("analysis_runs.id", ondelete="CASCADE"), nullable=False
    )
    camera_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("cameras.id", ondelete="RESTRICT"), nullable=False
    )
    zone_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("zones.id", ondelete="SET NULL")
    )
    zone_key_snapshot: Mapped[str | None] = mapped_column(String(64))
    zone_name_snapshot: Mapped[str | None] = mapped_column(String(160))
    zone_type_snapshot: Mapped[str | None] = mapped_column(String(20))
    primary_event_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("events.id", ondelete="SET NULL")
    )
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False)
    cause: Mapped[str] = mapped_column(Text, nullable=False)
    priority: Mapped[str] = mapped_column(String(20), nullable=False)
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="new", server_default="new")
    deduplication_key: Mapped[str | None] = mapped_column(String(255))
    occurrence_count: Mapped[int] = mapped_column(Integer, nullable=False, default=1, server_default="1")
    first_seen_video_ms: Mapped[int | None] = mapped_column(BigInteger)
    last_seen_video_ms: Mapped[int | None] = mapped_column(BigInteger)
    first_seen_at_utc: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_seen_at_utc: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    details: Mapped[dict[str, Any]] = mapped_column(JSON_VALUE, nullable=False, default=dict)
    explanation_version: Mapped[str | None] = mapped_column(String(40))

    analysis_run: Mapped[AnalysisRun] = relationship(back_populates="alerts")
    events: Mapped[list["AlertEvent"]] = relationship(back_populates="alert", cascade="all, delete-orphan")
    status_history: Mapped[list["AlertStatusHistory"]] = relationship(back_populates="alert", cascade="all, delete-orphan")


class AlertEvent(Base):
    __tablename__ = "alert_events"
    __table_args__ = (UniqueConstraint("alert_id", "event_id", name="uq_alert_events_pair"),)

    alert_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("alerts.id", ondelete="CASCADE"), primary_key=True
    )
    event_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("events.id", ondelete="RESTRICT"), primary_key=True
    )
    relationship_type: Mapped[str] = mapped_column(String(40), nullable=False, default="related")
    linked_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())

    alert: Mapped[Alert] = relationship(back_populates="events")


class AlertStatusHistory(TimestampMixin, Base):
    __tablename__ = "alert_status_history"
    __table_args__ = (Index("ix_alert_status_history_alert_created", "alert_id", "created_at"),)

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=_uuid)
    alert_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("alerts.id", ondelete="CASCADE"), nullable=False
    )
    previous_status: Mapped[str | None] = mapped_column(String(24))
    new_status: Mapped[str] = mapped_column(String(24), nullable=False)
    changed_by: Mapped[str] = mapped_column(String(160), nullable=False, default="system")
    reason: Mapped[str | None] = mapped_column(Text)
    change_metadata: Mapped[dict[str, Any]] = mapped_column(JSON_VALUE, nullable=False, default=dict)

    alert: Mapped[Alert] = relationship(back_populates="status_history")


class EventEvidence(Base):
    __tablename__ = "event_evidence"
    __table_args__ = (UniqueConstraint("event_id", "media_asset_id", name="uq_event_evidence_pair"),)

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=_uuid)
    event_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("events.id", ondelete="CASCADE"), nullable=False
    )
    media_asset_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("media_assets.id", ondelete="RESTRICT"), nullable=False
    )
    evidence_role: Mapped[str] = mapped_column(String(40), nullable=False, default="event_frame")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())


class AlertEvidence(Base):
    __tablename__ = "alert_evidence"
    __table_args__ = (UniqueConstraint("alert_id", "media_asset_id", name="uq_alert_evidence_pair"),)

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=_uuid)
    alert_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("alerts.id", ondelete="CASCADE"), nullable=False
    )
    media_asset_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("media_assets.id", ondelete="RESTRICT"), nullable=False
    )
    evidence_role: Mapped[str] = mapped_column(String(40), nullable=False, default="alert_frame")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())

class AnalysisRunStep(UpdatedTimestampMixin, Base):
    """Durable progress for each real processing stage in an analysis run."""
    __tablename__ = "analysis_run_steps"
    __table_args__ = (
        UniqueConstraint("analysis_run_id", "step_key", name="uq_analysis_run_steps_run_key"),
        CheckConstraint(
            "status IN ('pending', 'queued', 'running', 'completed', 'skipped', 'failed')",
            name="analysis_step_status_valid",
        ),
        CheckConstraint("progress_percent >= 0 AND progress_percent <= 100", name="analysis_step_progress_range"),
        CheckConstraint("step_order >= 0", name="analysis_step_order_nonnegative"),
        Index("ix_analysis_run_steps_run_order", "analysis_run_id", "step_order"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=_uuid)
    analysis_run_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("analysis_runs.id", ondelete="CASCADE"), nullable=False
    )
    step_key: Mapped[str] = mapped_column(String(80), nullable=False)
    title: Mapped[str] = mapped_column(String(160), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False, default="")
    step_order: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="pending", server_default="pending")
    progress_percent: Mapped[float] = mapped_column(Float, nullable=False, default=0.0, server_default="0")
    current_value: Mapped[int | None] = mapped_column(BigInteger)
    total_value: Mapped[int | None] = mapped_column(BigInteger)
    message: Mapped[str | None] = mapped_column(Text)
    details: Mapped[dict[str, Any]] = mapped_column(JSON_VALUE, nullable=False, default=dict)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    duration_ms: Mapped[int | None] = mapped_column(BigInteger)


class WorkerNode(UpdatedTimestampMixin, Base):
    """Heartbeat and capability information for an AI inference worker."""
    __tablename__ = "worker_nodes"
    __table_args__ = (
        CheckConstraint("status IN ('idle', 'busy', 'offline')", name="worker_status_valid"),
        Index("ix_worker_nodes_status_heartbeat", "status", "last_heartbeat_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=_uuid)
    worker_key: Mapped[str] = mapped_column(String(120), nullable=False, unique=True)
    name: Mapped[str] = mapped_column(String(160), nullable=False)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="idle", server_default="idle")
    current_analysis_run_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("analysis_runs.id", ondelete="SET NULL")
    )
    last_heartbeat_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())
    device_info: Mapped[dict[str, Any]] = mapped_column(JSON_VALUE, nullable=False, default=dict)
    model_manifest: Mapped[list[dict[str, Any]]] = mapped_column(JSON_VALUE, nullable=False, default=list)
