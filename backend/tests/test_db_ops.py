from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

try:
    from backend.scripts.db_ops import (
        DatabaseOperationError,
        EXPECTED_TABLES,
        parse_pipe_rows,
        sha256_file,
        verify_manifest,
    )
except ModuleNotFoundError:
    # Also support running unittest discovery with backend/ as the working directory.
    from scripts.db_ops import (
        DatabaseOperationError,
        EXPECTED_TABLES,
        parse_pipe_rows,
        sha256_file,
        verify_manifest,
    )


class DatabaseOperationsTests(unittest.TestCase):
    def test_expected_schema_table_inventory_has_21_tables(self):
        self.assertEqual(len(EXPECTED_TABLES), 21)
        self.assertIn("detections", EXPECTED_TABLES)
        self.assertIn("alerts", EXPECTED_TABLES)
        self.assertIn("anomaly_assessments", EXPECTED_TABLES)
        self.assertIn("camera_calibration_assets", EXPECTED_TABLES)
        self.assertIn("analysis_run_steps", EXPECTED_TABLES)
        self.assertIn("worker_nodes", EXPECTED_TABLES)

    def test_parse_psql_pipe_rows(self):
        parsed = parse_pipe_rows("alerts|3\ndetections|100\n\n")
        self.assertEqual(parsed, {"alerts": 3, "detections": 100})

    def test_sha256_file(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "sample.dump"
            path.write_bytes(b"database-backup")
            self.assertEqual(len(sha256_file(path)), 64)

    def test_verify_manifest_accepts_matching_checksum(self):
        with tempfile.TemporaryDirectory() as temp:
            backup = Path(temp) / "sample.dump"
            backup.write_bytes(b"sample-backup")
            manifest_path = Path(str(backup) + ".manifest.json")
            manifest_path.write_text(json.dumps({
                "sha256": sha256_file(backup),
                "size_bytes": backup.stat().st_size,
            }), encoding="utf-8")
            manifest = verify_manifest(backup)
            self.assertEqual(manifest["size_bytes"], len(b"sample-backup"))

    def test_verify_manifest_rejects_modified_backup(self):
        with tempfile.TemporaryDirectory() as temp:
            backup = Path(temp) / "sample.dump"
            backup.write_bytes(b"original")
            manifest_path = Path(str(backup) + ".manifest.json")
            manifest_path.write_text(json.dumps({"sha256": sha256_file(backup)}), encoding="utf-8")
            backup.write_bytes(b"tampered")
            with self.assertRaises(DatabaseOperationError):
                verify_manifest(backup)

    def test_verify_manifest_requires_sidecar(self):
        with tempfile.TemporaryDirectory() as temp:
            backup = Path(temp) / "sample.dump"
            backup.write_bytes(b"sample")
            with self.assertRaises(DatabaseOperationError):
                verify_manifest(backup)


if __name__ == "__main__":
    unittest.main()
