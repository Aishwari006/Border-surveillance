import unittest
from pydantic import ValidationError

from app.schemas.cameras import CameraCreate, ZoneSnapshot
from app.schemas.events import EventIn, EventBatchCreate
from app.schemas.alerts import AlertStatusUpdate


class TestAPISchemas(unittest.TestCase):
    def test_camera_key_validation(self):
        payload = CameraCreate(camera_key="CAM_001", name="North Gate")
        self.assertEqual(payload.camera_key, "CAM_001")

    def test_camera_key_rejects_spaces(self):
        with self.assertRaises(ValidationError):
            CameraCreate(camera_key="CAM 001", name="North Gate")

    def test_zone_polygon_must_be_normalized(self):
        with self.assertRaises(ValidationError):
            ZoneSnapshot(
                zone_id="ZONE_001", name="Restricted", zone_type="restricted",
                polygon_normalized=[[0, 0], [1.2, 0], [1, 1]],
            )

    def test_event_requires_idempotency_key(self):
        with self.assertRaises(ValidationError):
            EventIn(event_type="restricted_zone_entry")

    def test_engine_event_shape_is_accepted_and_extra_fields_preserved(self):
        event = EventIn(
            event_id="evt-1", camera_id="CAM_001", zone_id="ZONE_001",
            zone_name="North Restricted", zone_type="restricted",
            event_type="restricted_zone_entry", severity="high",
            trigger_reason="Track crossed into restricted polygon",
            class_name="person", global_class_id=0, source_model="coco",
            track_id=14, timestamp_sec=5.2, frame_index=156,
            point_xy=[125.0, 240.0], dwell_time_seconds=1.5,
        )
        self.assertEqual(event.event_type, "restricted_zone_entry")
        self.assertEqual(event.model_extra["dwell_time_seconds"], 1.5)

    def test_batch_rejects_empty_events(self):
        with self.assertRaises(ValidationError):
            EventBatchCreate(analysis_run_id="00000000-0000-0000-0000-000000000000", events=[])

    def test_status_values_are_restricted(self):
        with self.assertRaises(ValidationError):
            AlertStatusUpdate(status="closed", changed_by="operator")


if __name__ == "__main__":
    unittest.main()
