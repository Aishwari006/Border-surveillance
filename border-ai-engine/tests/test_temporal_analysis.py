import sys
import unittest
from pathlib import Path

ENGINE_DIR = Path(__file__).resolve().parents[1]
if str(ENGINE_DIR) not in sys.path:
    sys.path.insert(0, str(ENGINE_DIR))

from temporal_analyzer import TemporalAnalyzer
from loitering_detector import LoiteringDetector


ZONE = {
    "zone_id": "ZONE_001",
    "name": "Restricted Gate",
    "zone_type": "restricted",
    "polygon_normalized": [
        [0.2, 0.2], [0.8, 0.2], [0.8, 0.8], [0.2, 0.8]
    ],
    "monitored_global_class_ids": [0, 2, 80],
    "enabled": True,
    "loitering_threshold_seconds": 5.0,
    "stationary_vehicle_threshold_seconds": 3.0,
}


def tracked_object(class_name="person", class_id=0, track_id=11, x=50, y=60):
    return {
        "class_name": class_name,
        "global_class_id": class_id,
        "source_model": "coco",
        "confidence": 0.9,
        "bbox_xyxy": [x - 5, y - 20, x + 5, y],
        "footpoint": [x, y],
        "track_id": track_id,
    }


class TemporalAnalyzerTests(unittest.TestCase):
    def test_trajectory_distance_speed_and_direction(self):
        analyzer = TemporalAnalyzer(
            stationary_speed_threshold_px_per_sec=1.0,
            history_window_seconds=10.0,
        )
        obj = tracked_object(x=10, y=20)
        f0 = analyzer.update([obj], 0.0)["person:11"]
        obj = tracked_object(x=20, y=20)
        f1 = analyzer.update([obj], 1.0)["person:11"]
        obj = tracked_object(x=30, y=20)
        f2 = analyzer.update([obj], 2.0)["person:11"]

        self.assertAlmostEqual(f2["trajectory_length_px"], 20.0, places=2)
        self.assertAlmostEqual(f2["average_speed_px_per_sec"], 10.0, places=2)
        self.assertAlmostEqual(f2["heading_deg"], 0.0, places=2)
        self.assertEqual(f2["sample_count"], 3)
        self.assertEqual(f0["trajectory_length_px"], 0.0)

    def test_stationary_duration_accumulates_and_resets(self):
        analyzer = TemporalAnalyzer(stationary_speed_threshold_px_per_sec=2.0)
        analyzer.update([tracked_object("car", 2, 33, 50, 60)], 0.0)
        f1 = analyzer.update([tracked_object("car", 2, 33, 50, 60)], 1.0)["car:33"]
        f2 = analyzer.update([tracked_object("car", 2, 33, 50, 60)], 3.0)["car:33"]
        self.assertAlmostEqual(f1["stationary_duration_sec"], 1.0)
        self.assertAlmostEqual(f2["stationary_duration_sec"], 3.0)

        f3 = analyzer.update([tracked_object("car", 2, 33, 80, 60)], 4.0)["car:33"]
        self.assertEqual(f3["stationary_duration_sec"], 0.0)


class LoiteringDetectorTests(unittest.TestCase):
    def setUp(self):
        self.temporal = TemporalAnalyzer(stationary_speed_threshold_px_per_sec=1.0)
        self.loitering = LoiteringDetector(
            "CAM_001", [ZONE], 3,
            default_loitering_threshold_seconds=5.0,
            default_stationary_vehicle_threshold_seconds=3.0,
            stationary_speed_threshold_px_per_sec=1.0,
        )

    def update(self, time_sec, obj):
        features = self.temporal.update([obj], time_sec)
        return self.loitering.update(
            frame_index=int(time_sec * 10),
            timestamp_sec=time_sec,
            frame_shape=(100, 100, 3),
            objects=[obj],
            plates=[],
            motion_features=features,
        )

    def test_loitering_triggers_once_after_dwell_threshold(self):
        for t in [0, 1, 2, 3, 4]:
            events = self.update(t, tracked_object(x=50, y=60))
            self.assertEqual(events, [])
        events = self.update(5, tracked_object(x=50, y=60))
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0]["event_type"], "restricted_zone_loitering")
        self.assertEqual(events[0]["track_id"], 11)
        self.assertAlmostEqual(events[0]["dwell_time_seconds"], 5.0)
        self.assertEqual(self.update(6, tracked_object(x=50, y=60)), [])

    def test_leaving_zone_resets_dwell_and_reentry_starts_new_period(self):
        self.update(0, tracked_object(x=50, y=60))
        self.update(1, tracked_object(x=50, y=60))
        self.update(2, tracked_object(x=50, y=60))
        self.update(3, tracked_object(x=5, y=60))  # Outside
        self.update(4, tracked_object(x=50, y=60))  # New stay starts here
        self.update(5, tracked_object(x=50, y=60))
        self.update(6, tracked_object(x=50, y=60))
        self.update(7, tracked_object(x=50, y=60))
        self.update(8, tracked_object(x=50, y=60))
        events = self.update(9, tracked_object(x=50, y=60))
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0]["event_type"], "restricted_zone_loitering")

    def test_short_detection_gap_preserves_dwell(self):
        self.update(0, tracked_object(x=50, y=60))
        # One missed observation at t=1; same track returns within grace.
        features = self.temporal.update([], 1.0)
        self.loitering.update(
            frame_index=10, timestamp_sec=1.0, frame_shape=(100, 100, 3),
            objects=[], plates=[], motion_features=features,
        )
        all_events = []
        for t in [2, 3, 4, 5, 6, 7]:
            all_events.extend(self.update(t, tracked_object(x=50, y=60)))
        self.assertEqual(len(all_events), 1)
        self.assertEqual(all_events[0]["event_type"], "restricted_zone_loitering")

    def test_stationary_vehicle_stop(self):
        car = tracked_object("car", 2, 33, 50, 60)
        for t in [0, 1, 2]:
            self.update(t, car)
        events = self.update(3, car)
        self.assertTrue(any(e["event_type"] == "unusual_vehicle_stop" for e in events))

    def test_plate_selection_uses_associated_vehicle_track(self):
        plate_zone = {
            **ZONE,
            "monitored_global_class_ids": [80],
            "loitering_threshold_seconds": 2.0,
        }
        temporal = TemporalAnalyzer(stationary_speed_threshold_px_per_sec=1.0)
        detector = LoiteringDetector(
            "CAM_001", [plate_zone], 4, default_loitering_threshold_seconds=2.0
        )
        car = tracked_object("car", 2, 77, 50, 60)
        plate = {
            "class_name": "license_plate",
            "global_class_id": 80,
            "source_model": "license_plate",
            "confidence": 0.91,
            "bbox_xyxy": [45, 45, 55, 52],
            "vehicle_track_id": 77,
            "registration_number": "MH12AB1234",
            "ocr_confidence": 0.96,
        }
        for t in [0, 1]:
            motion = temporal.update([car], t)
            events = detector.update(
                frame_index=t * 10, timestamp_sec=t, frame_shape=(100, 100, 3),
                objects=[car], plates=[plate], motion_features=motion,
            )
        motion = temporal.update([car], 2)
        events = detector.update(
            frame_index=20, timestamp_sec=2, frame_shape=(100, 100, 3),
            objects=[car], plates=[plate], motion_features=motion,
        )
        plate_events = [e for e in events if e["global_class_id"] == 80]
        self.assertEqual(len(plate_events), 1)
        self.assertEqual(plate_events[0]["track_id"], 77)
        self.assertEqual(plate_events[0]["registration_number"], "MH12AB1234")

    def test_detection_without_track_id_does_not_generate_loitering(self):
        # A box without a stable track ID cannot establish a dwell period.
        untracked_person = tracked_object(x=50, y=60)
        untracked_person["track_id"] = None
        events = self.loitering.update(
            frame_index=0, timestamp_sec=0, frame_shape=(100, 100, 3),
            objects=[untracked_person], plates=[], motion_features={},
        )
        self.assertEqual(events, [])


if __name__ == "__main__":
    unittest.main(verbosity=2)
