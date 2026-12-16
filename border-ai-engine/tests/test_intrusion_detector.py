import sys
import unittest
from pathlib import Path

ENGINE_DIR = Path(__file__).resolve().parents[1]
if str(ENGINE_DIR) not in sys.path:
    sys.path.insert(0, str(ENGINE_DIR))

from intrusion_detector import IntrusionDetector


RESTRICTED_ZONE = {
    "zone_id": "ZONE_001",
    "name": "Restricted Gate",
    "zone_type": "restricted",
    "polygon_normalized": [
        [0.25, 0.25], [0.75, 0.25], [0.75, 0.75], [0.25, 0.75]
    ],
    "monitored_global_class_ids": [0, 2, 80, 81],
    "enabled": True,
}


def person(x: float, track_id: int = 7):
    return {
        "class_name": "person",
        "global_class_id": 0,
        "source_model": "coco",
        "confidence": 0.9,
        "bbox_xyxy": [x - 5, 40, x + 5, 60],
        "footpoint": [x, 60],
        "track_id": track_id,
    }


class IntrusionDetectorTests(unittest.TestCase):
    def setUp(self):
        self.detector = IntrusionDetector(
            "CAM_001", [RESTRICTED_ZONE], 1, boundary_hysteresis_px=2
        )

    def test_tracked_object_entry_then_exit(self):
        events = self.detector.update(
            frame_index=0, timestamp_sec=0, frame_shape=(100, 100, 3),
            objects=[person(10)], plates=[], faces=[]
        )
        self.assertEqual(events, [])

        events = self.detector.update(
            frame_index=1, timestamp_sec=0.1, frame_shape=(100, 100, 3),
            objects=[person(50)], plates=[], faces=[]
        )
        self.assertEqual([e["event_type"] for e in events], ["restricted_zone_entry"])

        events = self.detector.update(
            frame_index=2, timestamp_sec=0.2, frame_shape=(100, 100, 3),
            objects=[person(52)], plates=[], faces=[]
        )
        self.assertEqual(events, [])

        events = self.detector.update(
            frame_index=3, timestamp_sec=0.3, frame_shape=(100, 100, 3),
            objects=[person(90)], plates=[], faces=[]
        )
        self.assertEqual([e["event_type"] for e in events], ["restricted_zone_exit"])

    def test_first_seen_inside_is_presence_not_entry(self):
        detector = IntrusionDetector("CAM_001", [RESTRICTED_ZONE], 1)
        events = detector.update(
            frame_index=0, timestamp_sec=0, frame_shape=(100, 100, 3),
            objects=[person(50, 9)], plates=[], faces=[]
        )
        self.assertEqual(events[0]["event_type"], "restricted_zone_presence")
        self.assertEqual(events[0]["trigger_reason"], "first_observed_inside_zone")

    def test_plate_uses_associated_vehicle_track(self):
        plate_zone = {**RESTRICTED_ZONE, "monitored_global_class_ids": [80]}
        detector = IntrusionDetector(
            "CAM_001", [plate_zone], 1, boundary_hysteresis_px=0
        )
        car = {
            "class_name": "car", "global_class_id": 2,
            "source_model": "coco", "confidence": 0.95,
            "bbox_xyxy": [1, 1, 20, 20], "footpoint": [10, 20],
            "track_id": 33,
        }
        plate = {
            "class_name": "license_plate", "global_class_id": 80,
            "source_model": "license_plate", "confidence": 0.9,
            "bbox_xyxy": [4, 10, 12, 15], "vehicle_track_id": 33,
            "registration_number": "MH12AB1234", "ocr_confidence": 0.98,
        }
        detector.update(
            frame_index=0, timestamp_sec=0, frame_shape=(100, 100, 3),
            objects=[car], plates=[plate], faces=[]
        )
        car_inside = {**car, "bbox_xyxy": [40, 40, 60, 60], "footpoint": [50, 60]}
        events = detector.update(
            frame_index=1, timestamp_sec=0.1, frame_shape=(100, 100, 3),
            objects=[car_inside], plates=[plate], faces=[]
        )
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0]["global_class_id"], 80)
        self.assertEqual(events[0]["event_type"], "restricted_zone_entry")
        self.assertEqual(events[0]["registration_number"], "MH12AB1234")
        self.assertEqual(events[0]["tracking_mode"], "vehicle_track")

    def test_untracked_face_presence_is_rate_limited(self):
        face_zone = {**RESTRICTED_ZONE, "monitored_global_class_ids": [81]}
        detector = IntrusionDetector(
            "CAM_001", [face_zone], 1,
            untracked_presence_cooldown_seconds=5,
        )
        face = {
            "class_name": "face", "global_class_id": 81,
            "source_model": "face_detection", "confidence": 0.88,
            "bbox_xyxy": [45, 40, 55, 50],
        }
        first = detector.update(
            frame_index=0, timestamp_sec=0, frame_shape=(100, 100, 3),
            objects=[], plates=[], faces=[face]
        )
        second = detector.update(
            frame_index=1, timestamp_sec=0.5, frame_shape=(100, 100, 3),
            objects=[], plates=[], faces=[face]
        )
        third = detector.update(
            frame_index=2, timestamp_sec=5.1, frame_shape=(100, 100, 3),
            objects=[], plates=[], faces=[face]
        )
        self.assertEqual(first[0]["event_type"], "restricted_zone_presence")
        self.assertEqual(second, [])
        self.assertEqual(len(third), 1)


if __name__ == "__main__":
    unittest.main(verbosity=2)
