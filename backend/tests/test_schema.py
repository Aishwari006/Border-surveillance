import unittest

from sqlalchemy.dialects import postgresql
from sqlalchemy.schema import CreateIndex, CreateTable

from app.models import Base, Alert, AnalysisRun, Detection, Event, Track, TrackObservation


class DatabaseSchemaTests(unittest.TestCase):
    def test_expected_tables_exist(self):
        expected = {
            "cameras",
            "camera_calibration_assets",
            "zones",
            "zone_config_versions",
            "model_versions",
            "analysis_runs",
            "analysis_run_steps",
            "worker_nodes",
            "analysis_run_models",
            "media_assets",
            "detections",
            "tracks",
            "track_observations",
            "zone_occupancy_snapshots",
            "events",
            "anomaly_assessments",
            "alerts",
            "alert_events",
            "alert_status_history",
            "event_evidence",
            "alert_evidence",
        }
        self.assertEqual(expected, set(Base.metadata.tables))

    def test_event_schema_retains_frame_and_video_time(self):
        columns = set(Event.__table__.columns.keys())
        self.assertIn("frame_index", columns)
        self.assertIn("frame_number", columns)
        self.assertIn("video_timestamp_ms", columns)
        self.assertIn("occurred_at_utc", columns)
        self.assertIn("original_payload", columns)
        self.assertIn("trigger_reason", columns)

    def test_detection_schema_retains_class_and_box_fields(self):
        columns = set(Detection.__table__.columns.keys())
        for field in (
            "global_class_id",
            "model_class_id",
            "source_model",
            "confidence",
            "x1", "y1", "x2", "y2",
            "registration_number",
            "ocr_confidence",
            "raw_payload",
        ):
            self.assertIn(field, columns)

    def test_analysis_run_pins_camera_calibration(self):
        columns = AnalysisRun.__table__.columns
        self.assertIn("camera_calibration_asset_id", columns)
        foreign_keys = {fk.target_fullname for fk in columns["camera_calibration_asset_id"].foreign_keys}
        self.assertIn("camera_calibration_assets.id", foreign_keys)

    def test_tracking_schema_is_run_scoped(self):
        self.assertIn("analysis_run_id", TrackObservation.__table__.columns)
        self.assertNotIn("tracker_track_id", AnalysisRun.__table__.columns)
        self.assertIn("analysis_run_id", Track.__table__.columns)
        self.assertIn("tracker_track_id", Track.__table__.columns)

    def test_alert_status_and_deduplication_index_exist(self):
        indexes = {index.name for index in Alert.__table__.indexes}
        self.assertIn("uq_alerts_active_camera_dedup_key", indexes)
        check_sql = " ".join(str(item.sqltext) for item in Alert.__table__.constraints if hasattr(item, "sqltext"))
        self.assertIn("acknowledged", check_sql)
        self.assertIn("resolved", check_sql)

    def test_all_tables_compile_for_postgresql(self):
        dialect = postgresql.dialect()
        for table in Base.metadata.sorted_tables:
            sql = str(CreateTable(table).compile(dialect=dialect))
            self.assertIn(f"CREATE TABLE {table.name}", sql)
            for index in table.indexes:
                index_sql = str(CreateIndex(index).compile(dialect=dialect))
                self.assertIn("CREATE", index_sql)


if __name__ == "__main__":
    unittest.main()
