import sys
import unittest
from pathlib import Path

ENGINE = Path(__file__).resolve().parents[1]
if str(ENGINE) not in sys.path:
    sys.path.insert(0, str(ENGINE))

from crowd_analyzer import CrowdAnalyzer


ZONE = {
    "zone_id": "ZONE_001", "name": "Assembly Area", "zone_type": "monitored",
    "polygon_normalized": [[0.1, 0.1], [0.9, 0.1], [0.9, 0.9], [0.1, 0.9]],
    "monitored_global_class_ids": [0, 2, 80, 81], "enabled": True,
    "crowd_min_people": 3, "crowd_sustain_seconds": 2.0,
    "crowd_reset_below_count": 2,
}


def people(ids, x_positions=None):
    x_positions = x_positions or [30 + 10 * i for i in range(len(ids))]
    return [
        {"class_name": "person", "global_class_id": 0, "source_model": "coco",
         "confidence": 0.9, "bbox_xyxy": [x-4, 30, x+4, 60],
         "footpoint": [x, 60], "track_id": track_id}
        for track_id, x in zip(ids, x_positions)
    ]


class CrowdAnalyzerTests(unittest.TestCase):
    def setUp(self):
        self.analyzer = CrowdAnalyzer("CAM_001", [ZONE], 2, default_min_people=3, default_sustain_seconds=2)

    def update(self, t, ids):
        return self.analyzer.update(
            frame_index=int(t * 10), timestamp_sec=t,
            frame_shape=(100, 100, 3), objects=people(ids),
        )

    def test_unique_person_tracks_counted_inside_zone(self):
        result = self.update(0, [1, 2, 3])
        self.assertEqual(result["zones"][0]["person_count"], 3)
        self.assertEqual(result["zones"][0]["person_track_ids"], [1, 2, 3])
        self.assertGreater(result["zones"][0]["relative_density_people_per_normalized_frame_area"], 0)

    def test_untracked_person_boxes_are_not_counted(self):
        objs = people([1, 2])
        objs.append({**people([99])[0], "track_id": None})
        result = self.analyzer.update(frame_index=0, timestamp_sec=0, frame_shape=(100,100,3), objects=objs)
        self.assertEqual(result["zones"][0]["person_count"], 2)

    def test_crowd_event_requires_sustained_threshold_and_emits_once(self):
        self.assertEqual(self.update(0, [1, 2, 3])["events"], [])
        self.assertEqual(self.update(1, [1, 2, 3])["events"], [])
        event = self.update(2, [1, 2, 3])["events"]
        self.assertEqual(len(event), 1)
        self.assertEqual(event[0]["event_type"], "crowd_buildup")
        self.assertEqual(event[0]["person_count"], 3)
        self.assertEqual(self.update(3, [1, 2, 3])["events"], [])

    def test_drops_below_reset_count_rearms_new_episode(self):
        self.update(0, [1, 2, 3])
        self.update(2, [1, 2, 3])
        self.update(3, [1, 2])  # <= reset count (2)
        self.update(4, [1, 2, 3])
        events = self.update(6, [1, 2, 3])["events"]
        self.assertEqual(len(events), 1)

    def test_classes_not_selecting_person_do_not_run_crowd_logic(self):
        car_only_zone = {**ZONE, "monitored_global_class_ids": [2]}
        analyzer = CrowdAnalyzer("CAM_001", [car_only_zone], 2, default_min_people=3, default_sustain_seconds=0)
        result = analyzer.update(frame_index=0, timestamp_sec=0, frame_shape=(100,100,3), objects=people([1,2,3]))
        self.assertEqual(result["zones"], [])


if __name__ == "__main__":
    unittest.main(verbosity=2)
