import os
import unittest

# Importing the FastAPI router initializes SQLAlchemy's engine. A local SQLite
# URL is sufficient for route-registration tests; no DB connection is opened.
os.environ.setdefault("DATABASE_URL", "sqlite:///./m10_route_test.sqlite3")
os.environ.setdefault("DB_TARGET", "host")

from app.api.v1.endpoints.uploads import PLANNED_UPLOAD_STAGES
from app.main import app


class TestM10DashboardContracts(unittest.TestCase):
    def test_upload_pipeline_preseeds_all_known_processing_stages(self):
        keys = [item[0] for item in PLANNED_UPLOAD_STAGES]
        self.assertEqual(keys, [
            "download_source", "validate_video", "load_camera_zones",
            "register_models", "binary_screening", "videomae_classification",
            "frame_analysis", "write_outputs", "persist_results",
        ])
        self.assertEqual(len(keys), len(set(keys)))
        self.assertTrue(all(item[3] >= 0 for item in PLANNED_UPLOAD_STAGES))

    def test_dashboard_upload_and_live_progress_routes_are_registered(self):
        paths = {route.path for route in app.routes}
        self.assertIn("/api/v1/dashboard/overview", paths)
        self.assertIn("/api/v1/cameras/class-catalog", paths)
        self.assertIn("/api/v1/cameras/onboard", paths)
        self.assertIn("/api/v1/cameras/{camera_key}/configuration", paths)
        self.assertIn("/api/v1/cameras/{camera_key}/calibration", paths)
        self.assertIn("/api/v1/analysis-runs/upload", paths)
        self.assertIn("/api/v1/analysis-runs/{run_id}/steps", paths)
        self.assertIn("/api/v1/analysis-runs/{run_id}/steps/{step_key}", paths)
        self.assertIn("/api/v1/analysis-runs/{run_id}/detections", paths)
        self.assertIn("/api/v1/analysis-runs/{run_id}/tracks", paths)


if __name__ == "__main__":
    unittest.main()
