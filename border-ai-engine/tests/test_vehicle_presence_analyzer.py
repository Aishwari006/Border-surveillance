import sys
import unittest
from pathlib import Path

ENGINE = Path(__file__).resolve().parents[1]
if str(ENGINE) not in sys.path:
    sys.path.insert(0, str(ENGINE))

from vehicle_presence_analyzer import VehiclePresenceAnalyzer


ZONE = {
    "zone_id": "ZONE_001", "name": "Vehicle Bay", "zone_type": "monitored",
    "polygon_normalized": [[0.1, 0.1], [0.9, 0.1], [0.9, 0.9], [0.1, 0.9]],
    "monitored_global_class_ids": [2, 3, 5, 7, 80], "enabled": True,
}


def car(x=50, track_id=44, name="car", class_id=2):
    return {
        "class_name": name, "global_class_id": class_id, "source_model": "coco",
        "confidence": 0.95, "bbox_xyxy": [x-10, 35, x+10, 65],
        "footpoint": [x, 65], "track_id": track_id,
    }


class VehiclePresenceTests(unittest.TestCase):
    def setUp(self):
        self.analyzer = VehiclePresenceAnalyzer(
            "CAM_001", [ZONE], stationary_speed_threshold_px_per_sec=2,
            stationary_duration_threshold_seconds=3,
        )

    def update(self, t, objects, plates=None, features=None):
        return self.analyzer.update(
            timestamp_sec=t, frame_shape=(100, 100, 3), objects=objects,
            plates=plates or [], motion_features=features or {},
        )

    def test_vehicle_count_dwell_and_plate_text(self):
        plate = {
            "vehicle_track_id": 44, "registration_number": "MH12AB1234",
            "ocr_confidence": 0.97,
        }
        first = self.update(1, [car()], [plate])
        vehicle = first["zones"][0]["vehicles"][0]
        self.assertEqual(first["zones"][0]["vehicle_count"], 1)
        self.assertEqual(vehicle["registration_number"], "MH12AB1234")
        self.assertEqual(vehicle["zone_dwell_seconds"], 0)

        # Simulate the same vehicle being observed in each intervening second;
        # a 4-second jump would intentionally exceed the default 2-second gap grace.
        self.update(2, [car()])
        self.update(3, [car()])
        self.update(4, [car()])
        second = self.update(
            5, [car()], [],
            {"car:44": {"instantaneous_speed_px_per_sec": 0.5, "stationary_duration_sec": 4}},
        )
        vehicle = second["zones"][0]["vehicles"][0]
        self.assertEqual(vehicle["zone_dwell_seconds"], 4)
        self.assertEqual(vehicle["registration_number"], "MH12AB1234")
        self.assertTrue(vehicle["is_stationary"])

    def test_vehicle_leaving_zone_is_removed_from_occupancy(self):
        self.update(0, [car(x=50)])
        outside = self.update(1, [car(x=5)])
        self.assertEqual(outside["zones"][0]["vehicle_count"], 0)
        returned = self.update(2, [car(x=50)])
        self.assertEqual(returned["zones"][0]["vehicle_count"], 1)
        self.assertEqual(returned["zones"][0]["vehicles"][0]["zone_dwell_seconds"], 0)

    def test_unassociated_plate_only_zone_does_not_count_every_vehicle(self):
        plate_only = {**ZONE, "monitored_global_class_ids": [80]}
        analyzer = VehiclePresenceAnalyzer("CAM_001", [plate_only])
        # A vehicle without an associated detected plate is not eligible in a plate-only zone.
        result = analyzer.update(
            timestamp_sec=0, frame_shape=(100,100,3), objects=[car()], plates=[], motion_features={}
        )
        self.assertEqual(result["zones"][0]["vehicle_count"], 0)

    def test_class_counts_and_multiple_vehicles(self):
        result = self.update(0, [car(track_id=1), car(x=70, track_id=2, name="truck", class_id=7)])
        summary = result["zones"][0]
        self.assertEqual(summary["vehicle_count"], 2)
        self.assertEqual(summary["vehicle_class_counts"], {"car": 1, "truck": 1})


if __name__ == "__main__":
    unittest.main(verbosity=2)
