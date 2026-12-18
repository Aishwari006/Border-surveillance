"""Initial Border Surveillance relational schema.

Revision ID: 0001_initial_schema
Revises:
Create Date: 2026-12-18

This migration is intentionally explicit and static. It does not import the
current ORM metadata at runtime, so later model changes cannot silently alter
what this historical migration creates.
"""
from alembic import op

revision = "0001_initial_schema"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Tables and constraints are created in dependency order.
    op.execute("""
CREATE TABLE cameras (
	id UUID NOT NULL, 
	camera_key VARCHAR(64) NOT NULL, 
	name VARCHAR(160) NOT NULL, 
	location VARCHAR(255) NOT NULL, 
	description TEXT NOT NULL, 
	frame_width INTEGER, 
	frame_height INTEGER, 
	fps FLOAT, 
	enabled BOOLEAN DEFAULT true NOT NULL, 
	stream_endpoint TEXT, 
	stream_secret_ref VARCHAR(255), 
	extra_metadata JSONB NOT NULL, 
	created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
	updated_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
	CONSTRAINT pk_cameras PRIMARY KEY (id), 
	CONSTRAINT ck_cameras_frame_width_positive CHECK (frame_width IS NULL OR frame_width > 0), 
	CONSTRAINT ck_cameras_frame_height_positive CHECK (frame_height IS NULL OR frame_height > 0), 
	CONSTRAINT ck_cameras_fps_positive CHECK (fps IS NULL OR fps > 0), 
	CONSTRAINT uq_cameras_camera_key UNIQUE (camera_key)
);
""")

    op.execute("""
CREATE TABLE model_versions (
	id UUID NOT NULL, 
	model_key VARCHAR(100) NOT NULL, 
	model_name VARCHAR(180) NOT NULL, 
	model_version VARCHAR(80) NOT NULL, 
	task VARCHAR(80) NOT NULL, 
	framework VARCHAR(80) NOT NULL, 
	weights_filename VARCHAR(255), 
	weights_sha256 VARCHAR(64), 
	source_code_revision VARCHAR(80), 
	class_catalog JSONB NOT NULL, 
	inference_config JSONB NOT NULL, 
	active BOOLEAN DEFAULT true NOT NULL, 
	created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
	CONSTRAINT pk_model_versions PRIMARY KEY (id), 
	CONSTRAINT uq_model_versions_key_version UNIQUE (model_key, model_version)
);
""")

    op.execute("""
CREATE TABLE zone_config_versions (
	id UUID NOT NULL, 
	camera_id UUID NOT NULL, 
	config_version INTEGER NOT NULL, 
	schema_version INTEGER NOT NULL, 
	class_catalog_version INTEGER NOT NULL, 
	coordinate_space VARCHAR(40) NOT NULL, 
	config_payload JSONB NOT NULL, 
	created_by VARCHAR(160), 
	created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
	CONSTRAINT pk_zone_config_versions PRIMARY KEY (id), 
	CONSTRAINT uq_zone_config_camera_version UNIQUE (camera_id, config_version), 
	CONSTRAINT ck_zone_config_versions_config_version_nonnegative CHECK (config_version >= 0), 
	CONSTRAINT fk_zone_config_versions_camera_id_cameras FOREIGN KEY(camera_id) REFERENCES cameras (id) ON DELETE RESTRICT
);
""")

    op.execute("""
CREATE TABLE zones (
	id UUID NOT NULL, 
	camera_id UUID NOT NULL, 
	zone_key VARCHAR(64) NOT NULL, 
	name VARCHAR(160) NOT NULL, 
	zone_type VARCHAR(20) NOT NULL, 
	polygon_normalized JSONB NOT NULL, 
	monitored_classes JSONB NOT NULL, 
	monitored_global_class_ids JSONB NOT NULL, 
	enabled BOOLEAN DEFAULT true NOT NULL, 
	current_config_version INTEGER DEFAULT '0' NOT NULL, 
	created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
	updated_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
	CONSTRAINT pk_zones PRIMARY KEY (id), 
	CONSTRAINT uq_zones_camera_zone_key UNIQUE (camera_id, zone_key), 
	CONSTRAINT ck_zones_zone_type_valid CHECK (zone_type IN ('restricted', 'monitored', 'permitted')), 
	CONSTRAINT fk_zones_camera_id_cameras FOREIGN KEY(camera_id) REFERENCES cameras (id) ON DELETE RESTRICT
);
""")

    op.execute("""
CREATE TABLE analysis_runs (
	id UUID NOT NULL, 
	camera_id UUID NOT NULL, 
	zone_config_version_id UUID, 
	status VARCHAR(20) DEFAULT 'queued' NOT NULL, 
	trigger_type VARCHAR(40) NOT NULL, 
	source_video_uri TEXT NOT NULL, 
	source_video_filename VARCHAR(255) NOT NULL, 
	source_video_sha256 VARCHAR(64), 
	source_video_size_bytes BIGINT, 
	fps FLOAT, 
	frame_width INTEGER, 
	frame_height INTEGER, 
	total_frames BIGINT, 
	duration_ms BIGINT, 
	capture_started_at_utc TIMESTAMP WITH TIME ZONE, 
	processing_started_at TIMESTAMP WITH TIME ZONE, 
	processing_completed_at TIMESTAMP WITH TIME ZONE, 
	processing_duration_ms BIGINT, 
	pipeline_version VARCHAR(80), 
	run_config JSONB NOT NULL, 
	model_manifest JSONB NOT NULL, 
	summary JSONB NOT NULL, 
	error_code VARCHAR(100), 
	error_message TEXT, 
	created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
	updated_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
	CONSTRAINT pk_analysis_runs PRIMARY KEY (id), 
	CONSTRAINT ck_analysis_runs_analysis_status_valid CHECK (status IN ('queued', 'running', 'completed', 'failed', 'cancelled')), 
	CONSTRAINT ck_analysis_runs_total_frames_nonnegative CHECK (total_frames IS NULL OR total_frames >= 0), 
	CONSTRAINT ck_analysis_runs_fps_positive CHECK (fps IS NULL OR fps > 0), 
	CONSTRAINT fk_analysis_runs_camera_id_cameras FOREIGN KEY(camera_id) REFERENCES cameras (id) ON DELETE RESTRICT, 
	CONSTRAINT fk_analysis_runs_zone_config_version_id_zone_config_versions FOREIGN KEY(zone_config_version_id) REFERENCES zone_config_versions (id) ON DELETE SET NULL
);
""")

    op.execute("""
CREATE TABLE analysis_run_models (
	analysis_run_id UUID NOT NULL, 
	model_version_id UUID NOT NULL, 
	model_role VARCHAR(80) NOT NULL, 
	settings_snapshot JSONB NOT NULL, 
	CONSTRAINT pk_analysis_run_models PRIMARY KEY (analysis_run_id, model_version_id, model_role), 
	CONSTRAINT fk_analysis_run_models_analysis_run_id_analysis_runs FOREIGN KEY(analysis_run_id) REFERENCES analysis_runs (id) ON DELETE CASCADE, 
	CONSTRAINT fk_analysis_run_models_model_version_id_model_versions FOREIGN KEY(model_version_id) REFERENCES model_versions (id) ON DELETE RESTRICT
);
""")

    op.execute("""
CREATE TABLE anomaly_assessments (
	id UUID NOT NULL, 
	analysis_run_id UUID NOT NULL, 
	pipeline_name VARCHAR(120) NOT NULL, 
	binary_prediction VARCHAR(30) NOT NULL, 
	normal_score FLOAT, 
	suspicious_score FLOAT, 
	binary_threshold FLOAT, 
	sampled_frames INTEGER, 
	source_total_frames BIGINT, 
	source_fps FLOAT, 
	feature_shape JSONB, 
	stage2_status VARCHAR(40) NOT NULL, 
	stage2_predicted_category VARCHAR(120), 
	stage2_confidence FLOAT, 
	stage2_probabilities JSONB NOT NULL, 
	stage1_result JSONB NOT NULL, 
	stage2_result JSONB, 
	created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
	CONSTRAINT pk_anomaly_assessments PRIMARY KEY (id), 
	CONSTRAINT ck_anomaly_assessments_binary_prediction_valid CHECK (binary_prediction IN ('NORMAL', 'SUSPICIOUS')), 
	CONSTRAINT ck_anomaly_assessments_normal_score_range CHECK (normal_score IS NULL OR (normal_score >= 0 AND normal_score <= 1)), 
	CONSTRAINT ck_anomaly_assessments_suspicious_score_range CHECK (suspicious_score IS NULL OR (suspicious_score >= 0 AND suspicious_score <= 1)), 
	CONSTRAINT ck_anomaly_assessments_binary_threshold_range CHECK (binary_threshold IS NULL OR (binary_threshold >= 0 AND binary_threshold <= 1)), 
	CONSTRAINT ck_anomaly_assessments_stage2_confidence_range CHECK (stage2_confidence IS NULL OR (stage2_confidence >= 0 AND stage2_confidence <= 1)), 
	CONSTRAINT uq_anomaly_assessments_analysis_run_id UNIQUE (analysis_run_id), 
	CONSTRAINT fk_anomaly_assessments_analysis_run_id_analysis_runs FOREIGN KEY(analysis_run_id) REFERENCES analysis_runs (id) ON DELETE CASCADE
);
""")

    op.execute("""
CREATE TABLE media_assets (
	id UUID NOT NULL, 
	analysis_run_id UUID, 
	camera_id UUID, 
	asset_type VARCHAR(40) NOT NULL, 
	storage_provider VARCHAR(40) NOT NULL, 
	storage_key TEXT NOT NULL, 
	original_filename VARCHAR(255), 
	content_type VARCHAR(120), 
	size_bytes BIGINT, 
	sha256 VARCHAR(64), 
	frame_index BIGINT, 
	video_timestamp_ms BIGINT, 
	width INTEGER, 
	height INTEGER, 
	metadata_json JSONB NOT NULL, 
	created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
	CONSTRAINT pk_media_assets PRIMARY KEY (id), 
	CONSTRAINT ck_media_assets_asset_type_valid CHECK (asset_type IN ('source_video', 'annotated_video', 'alert_frame', 'event_frame', 'event_clip', 'tracking_jsonl', 'events_jsonl', 'detection_csv', 'summary_json', 'anomaly_report', 'other')), 
	CONSTRAINT ck_media_assets_size_nonnegative CHECK (size_bytes IS NULL OR size_bytes >= 0), 
	CONSTRAINT fk_media_assets_analysis_run_id_analysis_runs FOREIGN KEY(analysis_run_id) REFERENCES analysis_runs (id) ON DELETE SET NULL, 
	CONSTRAINT fk_media_assets_camera_id_cameras FOREIGN KEY(camera_id) REFERENCES cameras (id) ON DELETE SET NULL
);
""")

    op.execute("""
CREATE TABLE tracks (
	id UUID NOT NULL, 
	analysis_run_id UUID NOT NULL, 
	tracker_track_id BIGINT NOT NULL, 
	global_class_id INTEGER NOT NULL, 
	class_name VARCHAR(120) NOT NULL, 
	source_model VARCHAR(80) NOT NULL, 
	tracking_mode VARCHAR(40) NOT NULL, 
	first_seen_frame BIGINT, 
	last_seen_frame BIGINT, 
	first_seen_video_ms BIGINT, 
	last_seen_video_ms BIGINT, 
	best_registration_number VARCHAR(40), 
	best_ocr_confidence FLOAT, 
	summary JSONB NOT NULL, 
	CONSTRAINT pk_tracks PRIMARY KEY (id), 
	CONSTRAINT uq_tracks_run_model_class_tracker_id UNIQUE (analysis_run_id, source_model, global_class_id, tracker_track_id), 
	CONSTRAINT fk_tracks_analysis_run_id_analysis_runs FOREIGN KEY(analysis_run_id) REFERENCES analysis_runs (id) ON DELETE CASCADE
);
""")

    op.execute("""
CREATE TABLE zone_occupancy_snapshots (
	id BIGINT GENERATED BY DEFAULT AS IDENTITY, 
	analysis_run_id UUID NOT NULL, 
	zone_id UUID, 
	zone_key VARCHAR(64) NOT NULL, 
	zone_name_snapshot VARCHAR(160) NOT NULL, 
	zone_type_snapshot VARCHAR(20) NOT NULL, 
	config_version INTEGER, 
	frame_index BIGINT NOT NULL, 
	video_timestamp_ms BIGINT NOT NULL, 
	person_count INTEGER NOT NULL, 
	vehicle_count INTEGER NOT NULL, 
	occupied BOOLEAN NOT NULL, 
	person_track_ids JSONB NOT NULL, 
	vehicles JSONB NOT NULL, 
	metrics JSONB NOT NULL, 
	CONSTRAINT pk_zone_occupancy_snapshots PRIMARY KEY (id), 
	CONSTRAINT uq_zone_occupancy_run_zone_frame UNIQUE (analysis_run_id, zone_key, frame_index), 
	CONSTRAINT ck_zone_occupancy_snapshots_frame_index_nonnegative CHECK (frame_index >= 0), 
	CONSTRAINT ck_zone_occupancy_snapshots_occupancy_counts_nonnegative CHECK (person_count >= 0 AND vehicle_count >= 0), 
	CONSTRAINT fk_zone_occupancy_snapshots_analysis_run_id_analysis_runs FOREIGN KEY(analysis_run_id) REFERENCES analysis_runs (id) ON DELETE CASCADE, 
	CONSTRAINT fk_zone_occupancy_snapshots_zone_id_zones FOREIGN KEY(zone_id) REFERENCES zones (id) ON DELETE SET NULL
);
""")

    op.execute("""
CREATE TABLE detections (
	id BIGINT GENERATED BY DEFAULT AS IDENTITY, 
	analysis_run_id UUID NOT NULL, 
	track_id UUID, 
	associated_vehicle_track_id UUID, 
	frame_index BIGINT NOT NULL, 
	video_timestamp_ms BIGINT NOT NULL, 
	class_name VARCHAR(120) NOT NULL, 
	global_class_id INTEGER NOT NULL, 
	model_class_id INTEGER, 
	source_model VARCHAR(80) NOT NULL, 
	confidence FLOAT NOT NULL, 
	x1 FLOAT NOT NULL, 
	y1 FLOAT NOT NULL, 
	x2 FLOAT NOT NULL, 
	y2 FLOAT NOT NULL, 
	point_x FLOAT, 
	point_y FLOAT, 
	source_track_id BIGINT, 
	registration_number VARCHAR(40), 
	ocr_confidence FLOAT, 
	raw_payload JSONB NOT NULL, 
	CONSTRAINT pk_detections PRIMARY KEY (id), 
	CONSTRAINT ck_detections_frame_index_nonnegative CHECK (frame_index >= 0), 
	CONSTRAINT ck_detections_video_timestamp_nonnegative CHECK (video_timestamp_ms >= 0), 
	CONSTRAINT ck_detections_global_class_id_nonnegative CHECK (global_class_id >= 0), 
	CONSTRAINT ck_detections_confidence_range CHECK (confidence >= 0 AND confidence <= 1), 
	CONSTRAINT ck_detections_bbox_order_valid CHECK (x2 >= x1 AND y2 >= y1), 
	CONSTRAINT fk_detections_analysis_run_id_analysis_runs FOREIGN KEY(analysis_run_id) REFERENCES analysis_runs (id) ON DELETE CASCADE, 
	CONSTRAINT fk_detections_track_id_tracks FOREIGN KEY(track_id) REFERENCES tracks (id) ON DELETE SET NULL, 
	CONSTRAINT fk_detections_associated_vehicle_track_id_tracks FOREIGN KEY(associated_vehicle_track_id) REFERENCES tracks (id) ON DELETE SET NULL
);
""")

    op.execute("""
CREATE TABLE events (
	id UUID NOT NULL, 
	analysis_run_id UUID NOT NULL, 
	camera_id UUID NOT NULL, 
	zone_id UUID, 
	track_id UUID, 
	zone_config_version_id UUID, 
	zone_key_snapshot VARCHAR(64), 
	zone_name_snapshot VARCHAR(160), 
	zone_type_snapshot VARCHAR(20), 
	zone_config_version INTEGER, 
	source_event_key VARCHAR(100), 
	event_source VARCHAR(80) NOT NULL, 
	event_type VARCHAR(120) NOT NULL, 
	severity VARCHAR(20) NOT NULL, 
	trigger_reason TEXT, 
	class_name VARCHAR(120), 
	global_class_id INTEGER, 
	source_model VARCHAR(80), 
	source_track_id BIGINT, 
	frame_index BIGINT, 
	frame_number BIGINT, 
	video_timestamp_ms BIGINT, 
	occurred_at_utc TIMESTAMP WITH TIME ZONE, 
	point_x FLOAT, 
	point_y FLOAT, 
	detection_confidence FLOAT, 
	registration_number VARCHAR(40), 
	ocr_confidence FLOAT, 
	details JSONB NOT NULL, 
	original_payload JSONB NOT NULL, 
	created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
	CONSTRAINT pk_events PRIMARY KEY (id), 
	CONSTRAINT uq_events_run_source_event UNIQUE (analysis_run_id, source_event_key), 
	CONSTRAINT ck_events_severity_valid CHECK (severity IN ('low', 'medium', 'high', 'critical', 'info', 'unknown')), 
	CONSTRAINT ck_events_frame_index_nonnegative CHECK (frame_index IS NULL OR frame_index >= 0), 
	CONSTRAINT ck_events_video_timestamp_nonnegative CHECK (video_timestamp_ms IS NULL OR video_timestamp_ms >= 0), 
	CONSTRAINT fk_events_analysis_run_id_analysis_runs FOREIGN KEY(analysis_run_id) REFERENCES analysis_runs (id) ON DELETE CASCADE, 
	CONSTRAINT fk_events_camera_id_cameras FOREIGN KEY(camera_id) REFERENCES cameras (id) ON DELETE RESTRICT, 
	CONSTRAINT fk_events_zone_id_zones FOREIGN KEY(zone_id) REFERENCES zones (id) ON DELETE SET NULL, 
	CONSTRAINT fk_events_track_id_tracks FOREIGN KEY(track_id) REFERENCES tracks (id) ON DELETE SET NULL, 
	CONSTRAINT fk_events_zone_config_version_id_zone_config_versions FOREIGN KEY(zone_config_version_id) REFERENCES zone_config_versions (id) ON DELETE SET NULL
);
""")

    op.execute("""
CREATE TABLE track_observations (
	id BIGINT GENERATED BY DEFAULT AS IDENTITY, 
	analysis_run_id UUID NOT NULL, 
	track_id UUID NOT NULL, 
	frame_index BIGINT NOT NULL, 
	video_timestamp_ms BIGINT NOT NULL, 
	bbox JSONB, 
	center_x FLOAT, 
	center_y FLOAT, 
	footpoint_x FLOAT, 
	footpoint_y FLOAT, 
	instantaneous_speed_px_per_sec FLOAT, 
	average_speed_px_per_sec FLOAT, 
	speed_variance FLOAT, 
	trajectory_length_px FLOAT, 
	heading_degrees FLOAT, 
	direction_changes INTEGER, 
	stationary_duration_seconds FLOAT, 
	motion_features JSONB NOT NULL, 
	CONSTRAINT pk_track_observations PRIMARY KEY (id), 
	CONSTRAINT uq_track_observation_track_frame UNIQUE (track_id, frame_index), 
	CONSTRAINT ck_track_observations_frame_index_nonnegative CHECK (frame_index >= 0), 
	CONSTRAINT fk_track_observations_analysis_run_id_analysis_runs FOREIGN KEY(analysis_run_id) REFERENCES analysis_runs (id) ON DELETE CASCADE, 
	CONSTRAINT fk_track_observations_track_id_tracks FOREIGN KEY(track_id) REFERENCES tracks (id) ON DELETE CASCADE
);
""")

    op.execute("""
CREATE TABLE alerts (
	id UUID NOT NULL, 
	analysis_run_id UUID NOT NULL, 
	camera_id UUID NOT NULL, 
	zone_id UUID, 
	zone_key_snapshot VARCHAR(64), 
	zone_name_snapshot VARCHAR(160), 
	zone_type_snapshot VARCHAR(20), 
	primary_event_id UUID, 
	title VARCHAR(200) NOT NULL, 
	description TEXT NOT NULL, 
	cause TEXT NOT NULL, 
	priority VARCHAR(20) NOT NULL, 
	status VARCHAR(24) DEFAULT 'new' NOT NULL, 
	deduplication_key VARCHAR(255), 
	occurrence_count INTEGER DEFAULT '1' NOT NULL, 
	first_seen_video_ms BIGINT, 
	last_seen_video_ms BIGINT, 
	first_seen_at_utc TIMESTAMP WITH TIME ZONE, 
	last_seen_at_utc TIMESTAMP WITH TIME ZONE, 
	details JSONB NOT NULL, 
	explanation_version VARCHAR(40), 
	created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
	updated_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
	CONSTRAINT pk_alerts PRIMARY KEY (id), 
	CONSTRAINT ck_alerts_priority_valid CHECK (priority IN ('low', 'medium', 'high', 'critical')), 
	CONSTRAINT ck_alerts_status_valid CHECK (status IN ('new', 'acknowledged', 'investigating', 'resolved', 'dismissed')), 
	CONSTRAINT fk_alerts_analysis_run_id_analysis_runs FOREIGN KEY(analysis_run_id) REFERENCES analysis_runs (id) ON DELETE CASCADE, 
	CONSTRAINT fk_alerts_camera_id_cameras FOREIGN KEY(camera_id) REFERENCES cameras (id) ON DELETE RESTRICT, 
	CONSTRAINT fk_alerts_zone_id_zones FOREIGN KEY(zone_id) REFERENCES zones (id) ON DELETE SET NULL, 
	CONSTRAINT fk_alerts_primary_event_id_events FOREIGN KEY(primary_event_id) REFERENCES events (id) ON DELETE SET NULL
);
""")

    op.execute("""
CREATE TABLE event_evidence (
	id UUID NOT NULL, 
	event_id UUID NOT NULL, 
	media_asset_id UUID NOT NULL, 
	evidence_role VARCHAR(40) NOT NULL, 
	created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
	CONSTRAINT pk_event_evidence PRIMARY KEY (id), 
	CONSTRAINT uq_event_evidence_pair UNIQUE (event_id, media_asset_id), 
	CONSTRAINT fk_event_evidence_event_id_events FOREIGN KEY(event_id) REFERENCES events (id) ON DELETE CASCADE, 
	CONSTRAINT fk_event_evidence_media_asset_id_media_assets FOREIGN KEY(media_asset_id) REFERENCES media_assets (id) ON DELETE RESTRICT
);
""")

    op.execute("""
CREATE TABLE alert_events (
	alert_id UUID NOT NULL, 
	event_id UUID NOT NULL, 
	relationship_type VARCHAR(40) NOT NULL, 
	linked_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
	CONSTRAINT pk_alert_events PRIMARY KEY (alert_id, event_id), 
	CONSTRAINT uq_alert_events_pair UNIQUE (alert_id, event_id), 
	CONSTRAINT fk_alert_events_alert_id_alerts FOREIGN KEY(alert_id) REFERENCES alerts (id) ON DELETE CASCADE, 
	CONSTRAINT fk_alert_events_event_id_events FOREIGN KEY(event_id) REFERENCES events (id) ON DELETE RESTRICT
);
""")

    op.execute("""
CREATE TABLE alert_evidence (
	id UUID NOT NULL, 
	alert_id UUID NOT NULL, 
	media_asset_id UUID NOT NULL, 
	evidence_role VARCHAR(40) NOT NULL, 
	created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
	CONSTRAINT pk_alert_evidence PRIMARY KEY (id), 
	CONSTRAINT uq_alert_evidence_pair UNIQUE (alert_id, media_asset_id), 
	CONSTRAINT fk_alert_evidence_alert_id_alerts FOREIGN KEY(alert_id) REFERENCES alerts (id) ON DELETE CASCADE, 
	CONSTRAINT fk_alert_evidence_media_asset_id_media_assets FOREIGN KEY(media_asset_id) REFERENCES media_assets (id) ON DELETE RESTRICT
);
""")

    op.execute("""
CREATE TABLE alert_status_history (
	id UUID NOT NULL, 
	alert_id UUID NOT NULL, 
	previous_status VARCHAR(24), 
	new_status VARCHAR(24) NOT NULL, 
	changed_by VARCHAR(160) NOT NULL, 
	reason TEXT, 
	change_metadata JSONB NOT NULL, 
	created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
	CONSTRAINT pk_alert_status_history PRIMARY KEY (id), 
	CONSTRAINT fk_alert_status_history_alert_id_alerts FOREIGN KEY(alert_id) REFERENCES alerts (id) ON DELETE CASCADE
);
""")

    op.execute("""
CREATE INDEX ix_model_versions_weights_sha256 ON model_versions (weights_sha256);
""")

    op.execute("""
CREATE INDEX ix_analysis_runs_camera_created ON analysis_runs (camera_id, created_at);
""")

    op.execute("""
CREATE INDEX ix_analysis_runs_source_video_sha256 ON analysis_runs (source_video_sha256);
""")

    op.execute("""
CREATE INDEX ix_analysis_runs_status_created ON analysis_runs (status, created_at);
""")

    op.execute("""
CREATE INDEX ix_media_assets_run_type ON media_assets (analysis_run_id, asset_type);
""")

    op.execute("""
CREATE INDEX ix_media_assets_sha256 ON media_assets (sha256);
""")

    op.execute("""
CREATE INDEX ix_tracks_run_class ON tracks (analysis_run_id, class_name);
""")

    op.execute("""
CREATE INDEX ix_zone_occupancy_run_timestamp ON zone_occupancy_snapshots (analysis_run_id, video_timestamp_ms);
""")

    op.execute("""
CREATE INDEX ix_detections_run_class ON detections (analysis_run_id, global_class_id);
""")

    op.execute("""
CREATE INDEX ix_detections_run_frame ON detections (analysis_run_id, frame_index);
""")

    op.execute("""
CREATE INDEX ix_detections_track_frame ON detections (track_id, frame_index);
""")

    op.execute("""
CREATE INDEX ix_events_camera_created ON events (camera_id, created_at);
""")

    op.execute("""
CREATE INDEX ix_events_run_frame ON events (analysis_run_id, frame_index);
""")

    op.execute("""
CREATE INDEX ix_events_type_severity ON events (event_type, severity);
""")

    op.execute("""
CREATE INDEX ix_track_observations_run_frame ON track_observations (analysis_run_id, frame_index);
""")

    op.execute("""
CREATE INDEX ix_alerts_camera_status ON alerts (camera_id, status);
""")

    op.execute("""
CREATE INDEX ix_alerts_priority_status ON alerts (priority, status);
""")

    op.execute("""
CREATE UNIQUE INDEX uq_alerts_active_camera_dedup_key ON alerts (camera_id, deduplication_key) WHERE status IN ('new', 'acknowledged', 'investigating');
""")

    op.execute("""
CREATE INDEX ix_alert_status_history_alert_created ON alert_status_history (alert_id, created_at);
""")


def downgrade() -> None:
    # Drop in reverse dependency order.
    op.drop_table("alert_status_history")
    op.drop_table("alert_evidence")
    op.drop_table("alert_events")
    op.drop_table("event_evidence")
    op.drop_table("alerts")
    op.drop_table("track_observations")
    op.drop_table("events")
    op.drop_table("detections")
    op.drop_table("zone_occupancy_snapshots")
    op.drop_table("tracks")
    op.drop_table("media_assets")
    op.drop_table("anomaly_assessments")
    op.drop_table("analysis_run_models")
    op.drop_table("analysis_runs")
    op.drop_table("zones")
    op.drop_table("zone_config_versions")
    op.drop_table("model_versions")
    op.drop_table("cameras")
