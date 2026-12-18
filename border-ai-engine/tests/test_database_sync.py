import math
import unittest
from pathlib import Path

from database_sync import DatabaseSyncClient, _json_safe


class FakeDatabaseSyncClient(DatabaseSyncClient):
    def __init__(self, *, batch_frames=2):
        super().__init__(
            base_url="http://test-api",
            api_key="test-key",
            project_root=Path("."),
            batch_frames=batch_frames,
            timeout_seconds=1,
            retry_count=1,
        )
        self.calls = []
        self.analysis_run_id = "00000000-0000-0000-0000-000000000123"

    def _request(self, method, path, payload=None, *, expected_statuses=None):
        self.calls.append((method, path, payload))
        if path.endswith("/frames/batch"):
            frame_count = len(payload["frames"])
            return 200, {
                "frames_received": frame_count,
                "detections_received": 1,
                "detections_inserted": 1,
                "track_observations_upserted": 1,
                "zone_occupancy_snapshots_upserted": 1,
            }
        if path == "/events/batch":
            mapping = {
                event["source_event_key"]: f"db-{event['source_event_key']}"
                for event in payload["events"]
            }
            return 200, {
                "received": len(payload["events"]),
                "inserted": len(payload["events"]),
                "duplicates_ignored": 0,
                "event_id_map": mapping,
            }
        if path == "/alerts":
            return 201, {"alert": {"id": "db-alert-1"}}
        if path.endswith("/tracks/summary"):
            return 200, {"updated": len(payload["tracks"]), "missing_tracks": []}
        return 200, {"id": "asset-1"}


class TestDatabaseSyncClient(unittest.TestCase):
    def test_json_safe_replaces_non_finite_floats(self):
        converted = _json_safe({"nan": float("nan"), "pos_inf": float("inf"), "normal": 1.25})
        self.assertIsNone(converted["nan"])
        self.assertIsNone(converted["pos_inf"])
        self.assertEqual(converted["normal"], 1.25)

    def test_frame_batches_are_flushed_in_configured_sizes(self):
        client = FakeDatabaseSyncClient(batch_frames=2)
        for index in range(5):
            client.enqueue_frame({"frame_index": index, "timestamp_sec": index / 25})
        client.flush()
        frame_calls = [call for call in client.calls if call[1].endswith("/frames/batch")]
        self.assertEqual([len(call[2]["frames"]) for call in frame_calls], [2, 2, 1])
        self.assertEqual(client.stats["frames_sent"], 5)

    def test_frame_queue_excludes_events_sent_through_separate_endpoint(self):
        client = FakeDatabaseSyncClient()
        client.enqueue_frame({
            "frame_index": 1,
            "timestamp_sec": 0.04,
            "tracked_objects": [],
            "all_events": [{"event_id": "evt-1"}],
            "zone_events": [{"event_id": "evt-1"}],
        })
        self.assertEqual(len(client.pending_frames), 1)
        self.assertNotIn("all_events", client.pending_frames[0])
        self.assertNotIn("zone_events", client.pending_frames[0])

    def test_event_ingestion_is_idempotently_mapped_for_alerts(self):
        client = FakeDatabaseSyncClient()
        event = {
            "event_id": "event-local-1",
            "event_type": "restricted_zone_entry",
            "severity": "high",
            "camera_id": "CAM_001",
            "frame_index": 10,
            "timestamp_sec": 0.4,
        }
        client.enqueue_events([event, event])
        self.assertEqual(len(client.pending_events), 1)
        client.flush()
        self.assertEqual(client.event_id_map["event-local-1"], "db-event-local-1")
        self.assertEqual(client.stats["events_inserted"], 1)

    def test_alert_links_database_event_ids_and_is_synced_once_per_signature(self):
        client = FakeDatabaseSyncClient()
        event = {
            "event_id": "event-local-1",
            "source_event_key": "event-local-1",
            "event_type": "restricted_zone_entry",
            "severity": "high",
            "camera_id": "CAM_001",
            "frame_index": 10,
            "timestamp_sec": 0.4,
        }
        client.enqueue_events([event])
        alert = {
            "alert_id": "local-alert-1",
            "alert_title": "Restricted Zone Intrusion",
            "alert_type": "restricted_zone_entry",
            "priority": "HIGH",
            "cause": "A tracked person entered a restricted zone.",
            "related_event_ids": ["event-local-1"],
            "occurrence_count": 1,
            "updated_at_utc": "2026-12-18T00:00:00Z",
            "occurrences": [],
            "_deduplication_key": ["CAM_001", "ZONE_001", 14],
        }
        client.flush([alert])
        alert_calls = [call for call in client.calls if call[1] == "/alerts"]
        self.assertEqual(len(alert_calls), 1)
        self.assertEqual(alert_calls[0][2]["related_event_ids"], ["db-event-local-1"])
        self.assertEqual(client.alert_id_map["local-alert-1"], "db-alert-1")
        client.flush([alert])
        alert_calls_after_retry = [call for call in client.calls if call[1] == "/alerts"]
        self.assertEqual(len(alert_calls_after_retry), 1)


if __name__ == "__main__":
    unittest.main()
