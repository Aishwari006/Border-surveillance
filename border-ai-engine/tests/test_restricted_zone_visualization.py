import sys
import unittest
from pathlib import Path

import numpy as np

ENGINE = Path(__file__).resolve().parents[1]
if str(ENGINE) not in sys.path:
    sys.path.insert(0, str(ENGINE))

from zone_visualization import draw_restricted_zone_objects


RESTRICTED_ZONE = {
    "zone_id": "ZONE_RESTRICTED",
    "name": "Restricted area",
    "zone_type": "restricted",
    "polygon_normalized": [
        [0.2, 0.2], [0.8, 0.2], [0.8, 0.8], [0.2, 0.8]
    ],
    "enabled": True,
}


class RestrictedZoneVisualizationTests(unittest.TestCase):
    def test_tracked_object_inside_restricted_zone_gets_red_box(self):
        frame = np.zeros((100, 100, 3), dtype=np.uint8)
        obj = {
            "class_name": "person",
            "global_class_id": 0,
            "track_id": 7,
            "bbox_xyxy": [40, 40, 60, 75],
            "footpoint": [50, 75],
        }

        result = draw_restricted_zone_objects(
            frame, [RESTRICTED_ZONE], [obj], [], []
        )

        self.assertTupleEqual(tuple(result[40, 40]), (0, 0, 255))

    def test_object_outside_restricted_zone_is_not_redrawn(self):
        frame = np.zeros((100, 100, 3), dtype=np.uint8)
        obj = {
            "class_name": "person",
            "global_class_id": 0,
            "track_id": 8,
            "bbox_xyxy": [5, 5, 15, 20],
            "footpoint": [10, 20],
        }

        result = draw_restricted_zone_objects(
            frame, [RESTRICTED_ZONE], [obj], [], []
        )

        self.assertTupleEqual(tuple(result[5, 5]), (0, 0, 0))

    def test_associated_plate_is_highlighted_with_its_restricted_vehicle(self):
        frame = np.zeros((100, 100, 3), dtype=np.uint8)
        obj = {
            "class_name": "car",
            "global_class_id": 2,
            "track_id": 22,
            "bbox_xyxy": [30, 35, 70, 75],
            "footpoint": [50, 75],
        }
        plate = {
            "bbox_xyxy": [43, 60, 57, 67],
            "vehicle_track_id": 22,
            "registration_number": "MH12AB1234",
        }

        result = draw_restricted_zone_objects(
            frame, [RESTRICTED_ZONE], [obj], [plate], []
        )

        self.assertTupleEqual(tuple(result[60, 43]), (0, 0, 255))

    def test_face_center_inside_restricted_zone_is_highlighted(self):
        frame = np.zeros((100, 100, 3), dtype=np.uint8)
        face = {"bbox_xyxy": [44, 44, 56, 56]}

        result = draw_restricted_zone_objects(
            frame, [RESTRICTED_ZONE], [], [], [face]
        )

        self.assertTupleEqual(tuple(result[44, 44]), (0, 0, 255))


if __name__ == "__main__":
    unittest.main(verbosity=2)
