from __future__ import annotations

import argparse
import sys
from pathlib import Path

# Run this script from border-ai-engine so the project's existing modules
# (config, camera_registry, zone_manager, database_sync) resolve normally.
from config import CAMERA_CONFIG_DIR, PROJECT_ROOT
from camera_registry import CameraRegistry
from database_sync import DatabaseSyncClient, DatabaseSyncError
from zone_manager import ZoneManager


def main() -> int:
    parser = argparse.ArgumentParser(
        description=(
            "Synchronize one locally registered camera and its saved polygon "
            "zone configuration to PostgreSQL through the FastAPI service."
        )
    )
    parser.add_argument("--camera-id", required=True, help="Camera key, e.g. CAM_001")
    args = parser.parse_args()

    camera_id = args.camera_id.strip()
    registry = CameraRegistry(CAMERA_CONFIG_DIR)
    zone_manager = ZoneManager(CAMERA_CONFIG_DIR)

    camera = registry.get_camera(camera_id)
    if camera is None:
        print(
            f"ERROR: {camera_id!r} was not found in the local camera registry: "
            f"{CAMERA_CONFIG_DIR / 'cameras.json'}",
            file=sys.stderr,
        )
        print("Register the camera with camera_zone_editor.py first.", file=sys.stderr)
        return 2

    zone_config = zone_manager.get_config(camera_id)
    zones = zone_config.get("zones", [])
    if not zones:
        print(
            f"WARNING: {camera_id} has no saved zones. The camera will still be synced."
        )

    try:
        client = DatabaseSyncClient.from_project_environment(PROJECT_ROOT)
        if client is None:
            raise DatabaseSyncError(
                "Database sync is disabled. Check BORDER_DB_SYNC_ENABLED and "
                "API_INTERNAL_KEY in the repository-root .env file."
            )

        print(f"Synchronizing camera: {camera_id} - {camera.get('name', camera_id)}")
        print(f"Zone configuration version: {zone_config.get('config_version', 0)}")
        print(f"Zones to synchronize: {len(zones)}")
        client.sync_camera_and_zones(camera, zone_config)

        print("\nSUCCESS: Camera metadata and zone configuration synchronized to FastAPI/PostgreSQL.")
        print(f"Camera key: {camera_id}")
        print(f"Zone count: {len(zones)}")
        print(f"Configuration version: {zone_config.get('config_version', 0)}")
        print("Refresh the dashboard's Cameras & Zones page.")
        return 0
    except (DatabaseSyncError, OSError, ValueError, KeyError) as exc:
        print(f"ERROR: Camera synchronization failed: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
