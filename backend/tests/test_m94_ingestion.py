import unittest
from pydantic import ValidationError

from app.schemas.ingestion import FrameBatchCreate, TrackSummaryBatchCreate
from app.schemas.model_versions import AnalysisRunModelManifestCreate


class TestM94IngestionSchemas(unittest.TestCase):
    def test_frame_batch_accepts_engine_frame_payload(self):
        payload = FrameBatchCreate(frames=[{
            "frame_index": 12,
            "timestamp_sec": 0.48,
            "zone_config_version": 3,
            "tracked_objects": [{
                "class_name": "person",
                "global_class_id": 0,
                "source_model": "coco",
                "confidence": 0.91,
                "bbox_xyxy": [10, 20, 40, 90],
                "track_id": 14,
                "footpoint": [25, 90],
            }],
            "license_plates": [],
            "faces": [],
            "temporal_features": {"person:14": {
                "instantaneous_speed_px_per_sec": 4.2,
                "stationary_duration_sec": 0.0,
            }},
            "crowd_analysis": [{"zone_id": "ZONE_001", "person_count": 1}],
            "vehicle_presence": [{"zone_id": "ZONE_001", "vehicle_count": 0}],
            "all_events": [],
        }])
        self.assertEqual(payload.frames[0].frame_index, 12)
        self.assertEqual(payload.frames[0].tracked_objects[0]["track_id"], 14)
        self.assertEqual(payload.frames[0].temporal_features["person:14"]["instantaneous_speed_px_per_sec"], 4.2)

    def test_frame_batch_limit_is_enforced(self):
        with self.assertRaises(ValidationError):
            FrameBatchCreate(frames=[{"frame_index": i, "timestamp_sec": 0} for i in range(101)])

    def test_track_summary_payload_accepts_best_ocr(self):
        payload = TrackSummaryBatchCreate(tracks=[{
            "tracker_track_id": 7,
            "class_name": "car",
            "source_model": "coco",
            "first_seen_frame": 1,
            "last_seen_frame": 20,
            "best_registration_number": "MH12AB1234",
            "best_ocr_confidence": 0.95,
            "summary": {"observations": 20},
        }])
        self.assertEqual(payload.tracks[0].best_registration_number, "MH12AB1234")

    def test_model_manifest_accepts_hash_provenance(self):
        payload = AnalysisRunModelManifestCreate(models=[{
            "model_key": "coco_yolo26_detector",
            "model_name": "YOLO26n COCO object detector and tracker",
            "model_version": "sha256-" + "a" * 64,
            "model_role": "object_detector_tracker",
            "task": "object_detection_tracking",
            "framework": "ultralytics_pytorch",
            "weights_filename": "yolo26n.pt",
            "weights_sha256": "a" * 64,
            "class_catalog": {"global_class_ids": list(range(80))},
            "inference_config": {"confidence": 0.25},
        }])
        self.assertEqual(len(payload.models), 1)
        self.assertEqual(payload.models[0].weights_sha256, "a" * 64)


if __name__ == "__main__":
    unittest.main()
