from __future__ import annotations

import unittest

from app.schemas.cameras import ZoneConfigSnapshotCreate, ZoneSnapshot
from app.services.class_catalog import get_class_catalog


class CameraZoneOnboardingTests(unittest.TestCase):
    def test_class_catalog_has_stable_82_global_ids(self):
        catalog = get_class_catalog()
        self.assertEqual(len(catalog), 82)
        self.assertEqual([item["global_class_id"] for item in catalog], list(range(82)))
        self.assertEqual(catalog[0]["class_name"], "person")
        self.assertEqual(catalog[2]["class_name"], "car")
        self.assertEqual(catalog[80]["source_model"], "license_plate")
        self.assertEqual(catalog[81]["source_model"], "face_detection")

    def test_zone_accepts_normalized_polygon_and_three_zone_types(self):
        for zone_type in ("restricted", "monitored", "permitted"):
            zone = ZoneSnapshot(
                zone_id="ZONE_001",
                name="Test area",
                zone_type=zone_type,
                polygon_normalized=[[0.1, 0.1], [0.9, 0.1], [0.5, 0.9]],
                monitored_global_class_ids=[0, 2, 80],
            )
            self.assertEqual(zone.zone_type, zone_type)

    def test_zone_rejects_coordinates_outside_normalized_range(self):
        with self.assertRaises(ValueError):
            ZoneSnapshot(
                zone_id="ZONE_001", name="Bad", zone_type="restricted",
                polygon_normalized=[[0, 0], [1.1, 0], [0, 1]],
            )

    def test_zone_rejects_non_finite_coordinates(self):
        with self.assertRaises(ValueError):
            ZoneSnapshot(
                zone_id="ZONE_001", name="Bad", zone_type="restricted",
                polygon_normalized=[[0, 0], [float("nan"), 0.5], [0, 1]],
            )

    def test_zone_rejects_zero_area_polygon(self):
        with self.assertRaises(ValueError):
            ZoneSnapshot(
                zone_id="ZONE_001", name="Bad", zone_type="restricted",
                polygon_normalized=[[0.1, 0.1], [0.2, 0.2], [0.3, 0.3]],
            )

    def test_zone_snapshot_requires_normalized_coordinate_space(self):
        with self.assertRaises(ValueError):
            ZoneConfigSnapshotCreate(
                config_version=1,
                coordinate_space="pixels",
                zones=[],
            )


if __name__ == "__main__":
    unittest.main()
