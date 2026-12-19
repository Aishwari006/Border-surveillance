"""Authenticated, batched synchronization from the AI engine to the FastAPI service.

The AI engine never opens a PostgreSQL connection. It submits records to the
backend API, which owns validation, transactions and database access.
"""
from __future__ import annotations

import hashlib
import json
import math
import os
import time
import uuid
from pathlib import Path
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from cloudinary_storage import (
    WorkerCloudinaryError,
    make_public_id,
    resource_type_for,
    upload_local_file as upload_to_cloudinary,
)


class DatabaseSyncError(RuntimeError):
    """Raised when enabled database persistence cannot complete safely."""


def _read_env_file(project_root: Path) -> dict[str, str]:
    values: dict[str, str] = {}
    env_path = project_root / ".env"
    if not env_path.is_file():
        return values
    for raw_line in env_path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        if key:
            values[key] = value
    return values


def _truthy(value: str | None) -> bool:
    return str(value or "").strip().lower() in {"1", "true", "yes", "on"}


def _json_safe(value: Any) -> Any:
    if isinstance(value, Path):
        return str(value)
    if isinstance(value, dict):
        return {str(key): _json_safe(item) for key, item in value.items()}
    if isinstance(value, (list, tuple, set)):
        return [_json_safe(item) for item in value]
    if hasattr(value, "item") and callable(value.item):
        try:
            return _json_safe(value.item())
        except (TypeError, ValueError):
            pass
    if isinstance(value, float):
        return value if math.isfinite(value) else None
    if value is None or isinstance(value, (str, int, bool)):
        return value
    return str(value)


def _sha256_file(path: Path) -> str | None:
    if not path.is_file():
        return None
    digest = hashlib.sha256()
    with path.open("rb") as file:
        for chunk in iter(lambda: file.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


class DatabaseSyncClient:
    """Client for the M9.3 FastAPI database service.

    Frame observations are buffered and sent in batches. Event IDs, frame
    detection keys, client_run_key, media keys and alert deduplication keys make
    retries safe at the application level.
    """

    def __init__(
        self,
        *,
        base_url: str,
        api_key: str,
        project_root: str | Path,
        batch_frames: int = 25,
        timeout_seconds: float = 30.0,
        retry_count: int = 3,
    ) -> None:
        if not api_key.strip():
            raise ValueError("API_INTERNAL_KEY is required when database sync is enabled.")
        if batch_frames < 1 or batch_frames > 100:
            raise ValueError("batch_frames must be between 1 and 100 (the API batch limit).")
        self.base_url = base_url.rstrip("/")
        self.api_root = f"{self.base_url}/api/v1"
        self.api_key = api_key.strip()
        self.project_root = Path(project_root).resolve()
        self.batch_frames = int(batch_frames)
        self.timeout_seconds = float(timeout_seconds)
        self.retry_count = max(1, int(retry_count))

        self.analysis_run_id: str | None = None
        self.worker_id: str | None = None
        self.client_run_key = str(uuid.uuid4())
        self.pending_frames: list[dict[str, Any]] = []
        self.pending_events: list[dict[str, Any]] = []
        self._queued_event_keys: set[str] = set()
        self.event_id_map: dict[str, str] = {}
        self.alert_id_map: dict[str, str] = {}
        self._synced_alert_signatures: dict[str, str] = {}
        self._registered_assets: dict[str, str] = {}
        self._file_sha256_cache: dict[str, str | None] = {}
        self._linked_evidence: set[tuple[str, str, str]] = set()
        self.stats: dict[str, int] = {
            "frames_sent": 0,
            "detections_received": 0,
            "detections_inserted": 0,
            "track_observations_upserted": 0,
            "zone_occupancy_snapshots_upserted": 0,
            "events_received": 0,
            "events_inserted": 0,
            "events_duplicates_ignored": 0,
            "alerts_synced": 0,
            "media_assets_registered": 0,
        }

    @classmethod
    def from_project_environment(cls, project_root: str | Path) -> "DatabaseSyncClient | None":
        root = Path(project_root).resolve()
        file_env = _read_env_file(root)

        def value(name: str, default: str = "") -> str:
            return os.environ.get(name, file_env.get(name, default))

        enabled_value = value("BORDER_DB_SYNC_ENABLED", "")
        api_key = value("API_INTERNAL_KEY", "")
        # Once the M9.3 internal API key is configured, database persistence is
        # enabled by default. Set BORDER_DB_SYNC_ENABLED=false to opt out.
        enabled = _truthy(enabled_value) if enabled_value else bool(api_key)
        if not enabled:
            print("[DB SYNC] Disabled. Local JSONL/CSV outputs remain enabled.")
            return None
        if not api_key:
            raise DatabaseSyncError(
                "Database sync is enabled, but API_INTERNAL_KEY is missing from the root .env."
            )

        base_url = value("BORDER_API_BASE_URL", "http://border-surveillance-api:8000")
        batch_frames = int(value("BORDER_DB_SYNC_BATCH_FRAMES", "25"))
        timeout = float(value("BORDER_DB_SYNC_TIMEOUT_SECONDS", "30"))
        return cls(
            base_url=base_url,
            api_key=api_key,
            project_root=root,
            batch_frames=batch_frames,
            timeout_seconds=timeout,
        )

    def _request(
        self,
        method: str,
        path: str,
        payload: dict[str, Any] | None = None,
        *,
        expected_statuses: set[int] | None = None,
    ) -> tuple[int, Any]:
        expected = expected_statuses or {200, 201}
        url = f"{self.api_root}{path}"
        body = None if payload is None else json.dumps(_json_safe(payload), ensure_ascii=False).encode("utf-8")
        headers = {"Accept": "application/json", "X-API-Key": self.api_key}
        if body is not None:
            headers["Content-Type"] = "application/json"
        request = Request(url, data=body, headers=headers, method=method.upper())
        last_error: Exception | None = None

        for attempt in range(self.retry_count):
            try:
                with urlopen(request, timeout=self.timeout_seconds) as response:
                    status_code = int(response.status)
                    raw = response.read()
                    parsed = json.loads(raw.decode("utf-8")) if raw else None
                    if status_code not in expected:
                        raise DatabaseSyncError(f"{method} {path} returned HTTP {status_code}: {parsed}")
                    return status_code, parsed
            except HTTPError as exc:
                raw = exc.read()
                try:
                    detail = json.loads(raw.decode("utf-8")) if raw else str(exc)
                except json.JSONDecodeError:
                    detail = raw.decode("utf-8", errors="replace")
                if exc.code in expected:
                    return exc.code, detail
                if exc.code >= 500 and attempt + 1 < self.retry_count:
                    last_error = DatabaseSyncError(f"HTTP {exc.code} for {method} {path}: {detail}")
                    time.sleep(0.5 * (2 ** attempt))
                    continue
                raise DatabaseSyncError(f"HTTP {exc.code} for {method} {path}: {detail}") from exc
            except (URLError, TimeoutError, OSError) as exc:
                last_error = exc
                if attempt + 1 < self.retry_count:
                    time.sleep(0.5 * (2 ** attempt))
                    continue
                break
            except json.JSONDecodeError as exc:
                raise DatabaseSyncError(f"API returned invalid JSON for {method} {path}.") from exc

        raise DatabaseSyncError(
            f"Could not reach the Border Surveillance API at {url}: {last_error}"
        ) from last_error

    def _file_sha256(self, path: str | Path) -> str | None:
        resolved = Path(path).resolve()
        cache_key = str(resolved)
        if cache_key not in self._file_sha256_cache:
            self._file_sha256_cache[cache_key] = _sha256_file(resolved)
        return self._file_sha256_cache[cache_key]

    def _storage_key(self, path: str | Path) -> str:
        resolved = Path(path).resolve()
        try:
            return resolved.relative_to(self.project_root).as_posix()
        except ValueError:
            # For the initial local-storage deployment, preserve the absolute
            # path as the storage key when the asset is outside the repo mount.
            return resolved.as_posix()

    def sync_camera_and_zones(self, camera: dict[str, Any], zone_config: dict[str, Any]) -> None:
        camera_key = str(camera["camera_id"])
        camera_payload = {
            "camera_key": camera_key,
            "name": str(camera.get("name") or camera_key),
            "location": str(camera.get("location") or ""),
            "description": str(camera.get("description") or ""),
            "frame_width": int(camera["frame_width"]) if camera.get("frame_width") else None,
            "frame_height": int(camera["frame_height"]) if camera.get("frame_height") else None,
            "fps": float(camera["fps"]) if camera.get("fps") else None,
            "enabled": bool(camera.get("enabled", True)),
            "extra_metadata": {
                "registry_created_at": camera.get("created_at"),
                "registry_updated_at": camera.get("updated_at"),
            },
        }
        status_code, existing = self._request(
            "GET", f"/cameras/{camera_key}", expected_statuses={200, 404}
        )
        if status_code == 404:
            self._request("POST", "/cameras", camera_payload, expected_statuses={201, 409})
            # A concurrent sync may have created it; in either case patch below
            # ensures the stored metadata matches this local registry record.
        self._request("PATCH", f"/cameras/{camera_key}", {
            key: value for key, value in camera_payload.items() if key != "camera_key"
        })

        zones = []
        for zone in zone_config.get("zones", []):
            zones.append({
                "zone_id": str(zone["zone_id"]),
                "name": str(zone.get("name") or zone["zone_id"]),
                "zone_type": str(zone["zone_type"]),
                "polygon_normalized": zone["polygon_normalized"],
                "monitored_classes": zone.get("monitored_classes", []),
                "monitored_global_class_ids": zone.get("monitored_global_class_ids", []),
                "enabled": bool(zone.get("enabled", True)),
            })
        snapshot = {
            "config_version": int(zone_config.get("config_version", 0)),
            "schema_version": int(zone_config.get("schema_version", 2)),
            "class_catalog_version": int(zone_config.get("class_catalog_version", 1)),
            "coordinate_space": str(zone_config.get("coordinate_space", "normalized_0_1")),
            "zones": zones,
        }
        self._request("POST", f"/cameras/{camera_key}/zone-config-versions", snapshot, expected_statuses={200, 201})

    def attach_existing_analysis_run(self, analysis_run_id: str, worker_id: str | None = None) -> None:
        """Attach this sync client to a run already created by the upload queue."""
        self.analysis_run_id = str(analysis_run_id)
        self.worker_id = str(worker_id) if worker_id else None

    def update_analysis_run_metadata(
        self,
        *,
        fps: float,
        width: int,
        height: int,
        total_frames: int,
        run_config: dict[str, Any],
        model_manifest: list[dict[str, Any]],
    ) -> None:
        if not self.analysis_run_id:
            raise DatabaseSyncError("Cannot update metadata before attaching to an analysis run.")
        self._request("PATCH", f"/analysis-runs/{self.analysis_run_id}/metadata", {
            "fps": float(fps), "frame_width": int(width), "frame_height": int(height),
            "total_frames": int(total_frames),
            "duration_ms": int(round(total_frames / fps * 1000)) if fps > 0 else None,
            "pipeline_version": "border-ai-engine-m10-dashboard",
            "run_config": _json_safe(run_config), "model_manifest": _json_safe(model_manifest),
        })

    def update_step(
        self, step_key: str, *, title: str, description: str = "", step_order: int,
        status: str, progress_percent: float = 0.0, current_value: int | None = None,
        total_value: int | None = None, message: str | None = None,
        details: dict[str, Any] | None = None,
    ) -> None:
        if not self.analysis_run_id:
            return
        payload = {
            "title": title, "description": description, "step_order": int(step_order),
            "status": status, "progress_percent": max(0.0, min(100.0, float(progress_percent))),
            "current_value": current_value, "total_value": total_value, "message": message,
            "details": _json_safe(details or {}), "worker_id": self.worker_id,
        }
        self._request("PUT", f"/analysis-runs/{self.analysis_run_id}/steps/{step_key}", payload)

    def create_analysis_run(
        self,
        *,
        camera_key: str,
        video_path: Path,
        fps: float,
        width: int,
        height: int,
        total_frames: int,
        zone_config_version: int,
        run_config: dict[str, Any],
        model_manifest: list[dict[str, Any]],
    ) -> str:
        video_path = Path(video_path).resolve()
        stat = video_path.stat()
        video_sha = self._file_sha256(video_path)
        payload = {
            "camera_key": camera_key,
            "client_run_key": self.client_run_key,
            "source_video_uri": str(video_path),
            "source_video_filename": video_path.name,
            "zone_config_version": int(zone_config_version),
            "trigger_type": "manual",
            "source_video_sha256": video_sha,
            "source_video_size_bytes": stat.st_size,
            "fps": float(fps),
            "frame_width": int(width),
            "frame_height": int(height),
            "total_frames": int(total_frames),
            "duration_ms": int(round(total_frames / fps * 1000)) if fps > 0 else None,
            "capture_started_at_utc": None,
            "pipeline_version": "border-ai-engine-m9.4",
            "run_config": _json_safe(run_config),
            "model_manifest": _json_safe(model_manifest),
        }
        _, result = self._request("POST", "/analysis-runs", payload, expected_statuses={200, 201})
        self.analysis_run_id = str(result["id"])
        return self.analysis_run_id

    def register_model_manifest(self, models: list[dict[str, Any]]) -> None:
        if not self.analysis_run_id or not models:
            return
        payload = {"models": _json_safe(models)}
        self._request(
            "POST",
            f"/analysis-runs/{self.analysis_run_id}/model-manifest",
            payload,
        )

    def register_media_asset(
        self,
        *,
        path: str | Path,
        asset_type: str,
        frame_index: int | None = None,
        video_timestamp_ms: int | None = None,
        width: int | None = None,
        height: int | None = None,
        metadata: dict[str, Any] | None = None,
    ) -> str | None:
        if not self.analysis_run_id:
            raise DatabaseSyncError("Cannot register media before creating an analysis run.")
        file_path = Path(path).resolve()
        if not file_path.is_file():
            return None
        local_storage_key = self._storage_key(file_path)
        cache_key = f"{asset_type}:{local_storage_key}"
        if cache_key in self._registered_assets:
            return self._registered_assets[cache_key]
        suffix = file_path.suffix.lower()
        content_type = {
            ".mp4": "video/mp4", ".mov": "video/quicktime", ".mkv": "video/x-matroska",
            ".avi": "video/x-msvideo", ".m4v": "video/x-m4v", ".webm": "video/webm",
            ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".png": "image/png",
            ".webp": "image/webp", ".json": "application/json",
            ".jsonl": "application/x-ndjson", ".csv": "text/csv",
        }.get(suffix, "application/octet-stream")
        resource_type = resource_type_for(file_path)
        file_env = _read_env_file(self.project_root)
        cloudinary_folder = os.environ.get(
            "CLOUDINARY_UPLOAD_FOLDER",
            file_env.get("CLOUDINARY_UPLOAD_FOLDER", "border-surveillance"),
        )
        public_id = make_public_id(
            analysis_run_id=self.analysis_run_id,
            asset_type=asset_type,
            file_path=file_path,
            resource_type=resource_type,
            folder=cloudinary_folder,
        )
        try:
            uploaded = upload_to_cloudinary(
                file_path,
                public_id=public_id,
                resource_type=resource_type,
                project_root=self.project_root,
            )
        except WorkerCloudinaryError as exc:
            raise DatabaseSyncError(str(exc)) from exc

        metadata_json = dict(metadata or {})
        metadata_json.update({
            "storage_mode": "cloudinary",
            "cloudinary": {
                "resource_type": resource_type,
                "delivery_type": "authenticated",
                "format": uploaded.get("format"),
                "version": uploaded.get("version"),
                "asset_id": uploaded.get("asset_id"),
            },
        })
        storage_key = str(uploaded["public_id"])
        payload = {
            "asset_type": asset_type,
            "storage_provider": "cloudinary",
            "storage_key": storage_key,
            "original_filename": file_path.name,
            "content_type": content_type,
            "size_bytes": file_path.stat().st_size,
            "sha256": self._file_sha256(file_path),
            "frame_index": frame_index,
            "video_timestamp_ms": video_timestamp_ms,
            "width": width,
            "height": height,
            "metadata_json": metadata_json,
        }
        _, result = self._request(
            "POST", f"/analysis-runs/{self.analysis_run_id}/media-assets", payload
        )
        asset_id = str(result["id"])
        self._registered_assets[cache_key] = asset_id
        self.stats["media_assets_registered"] += 1
        return asset_id

    def save_anomaly_assessment(self, report: dict[str, Any] | None) -> None:
        if not report or not self.analysis_run_id:
            return
        binary = report.get("stage_1_binary_classification") or {}
        stage2 = report.get("stage_2_videomae_classification") or {}
        stage2_status = report.get("stage_2_status", "skipped_normal_video")
        if stage2_status not in {"completed", "skipped_normal_video"}:
            stage2_status = "completed" if stage2 else "skipped_normal_video"
        probabilities = stage2.get("average_class_probabilities") or {}
        payload = {
            "pipeline_name": report.get("pipeline", "binary_screening_then_14_class_videomae"),
            "binary_prediction": str(binary.get("prediction", "NORMAL")).upper(),
            "normal_score": binary.get("normal_score"),
            "suspicious_score": binary.get("suspicious_score"),
            "binary_threshold": binary.get("threshold"),
            "sampled_frames": binary.get("sampled_frames"),
            "source_total_frames": binary.get("source_total_frames"),
            "source_fps": binary.get("source_fps"),
            "feature_shape": binary.get("feature_shape"),
            "stage2_status": stage2_status,
            "stage2_predicted_category": stage2.get("final_category"),
            "stage2_confidence": stage2.get("final_confidence"),
            "stage2_probabilities": probabilities,
            "stage1_result": binary,
            "stage2_result": stage2 if stage2 else None,
        }
        self._request("POST", f"/analysis-runs/{self.analysis_run_id}/anomaly-assessment", payload, expected_statuses={200, 201})

    def enqueue_frame(self, frame_record: dict[str, Any]) -> None:
        # Send only the frame fields consumed by the ingestion schema. Events
        # are sent separately through /events/batch, avoiding a second copy of
        # potentially large event/evidence payloads in every frame request.
        fields = (
            "frame_index",
            "timestamp_sec",
            "zone_config_version",
            "tracked_objects",
            "license_plates",
            "faces",
            "temporal_features",
            "crowd_analysis",
            "vehicle_presence",
        )
        compact_record = {key: frame_record[key] for key in fields if key in frame_record}
        self.pending_frames.append(_json_safe(compact_record))

    def enqueue_events(self, events: list[dict[str, Any]]) -> None:
        for index, event in enumerate(events or []):
            if not isinstance(event, dict):
                continue
            item = _json_safe(event)
            source_key = str(item.get("source_event_key") or item.get("event_id") or "")
            if not source_key:
                # Stable within an analysis run and frame, including retries.
                frame_index = item.get("frame_index", "no-frame")
                canonical = json.dumps(item, sort_keys=True, ensure_ascii=False)
                source_key = str(uuid.uuid5(
                    uuid.NAMESPACE_URL,
                    f"{self.analysis_run_id}|event|{frame_index}|{index}|{canonical}",
                ))
            item["event_id"] = source_key
            item["source_event_key"] = source_key
            item.setdefault("event_source", "video_pipeline")
            item.setdefault("camera_id", None)
            severity = str(item.get("severity", "unknown")).lower()
            if severity not in {"low", "medium", "high", "critical", "info", "unknown"}:
                severity = "unknown"
            item["severity"] = severity
            if source_key not in self._queued_event_keys and source_key not in self.event_id_map:
                self.pending_events.append(item)
                self._queued_event_keys.add(source_key)

    def enqueue_anomaly_alert_events(self, alerts: list[dict[str, Any]]) -> None:
        """Ensure video-level classifier alerts have canonical Event rows too."""
        for alert in alerts or []:
            for occurrence in alert.get("occurrences", []):
                source = occurrence.get("source_event")
                event_id = str(occurrence.get("event_id") or "")
                if isinstance(source, dict):
                    event = dict(source)
                    event.setdefault("event_id", event_id)
                    event.setdefault("event_type", occurrence.get("event_type", alert.get("alert_type", "video_suspicious_activity")))
                    event.setdefault("severity", str(occurrence.get("priority", alert.get("priority", "MEDIUM"))).lower())
                    event.setdefault("camera_id", (occurrence.get("camera") or alert.get("camera") or {}).get("camera_id"))
                    event.setdefault("event_source", "video_pipeline")
                else:
                    classification = occurrence.get("classification_details") or {}
                    stage2 = classification.get("stage_2_videomae_classification") or {}
                    event = {
                        "event_id": event_id,
                        "source_event_key": event_id,
                        "camera_id": (occurrence.get("camera") or alert.get("camera") or {}).get("camera_id"),
                        "event_source": "two_stage_anomaly_pipeline",
                        "event_type": occurrence.get("event_type") or alert.get("alert_type") or "video_suspicious_activity",
                        "severity": str(occurrence.get("priority") or alert.get("priority") or "MEDIUM").lower(),
                        "trigger_reason": occurrence.get("trigger_reason"),
                        "class_name": stage2.get("final_category"),
                        "source_model": "videomae_14_class",
                        "details": occurrence,
                        "frame_index": None,
                        "timestamp_sec": None,
                        "frame_localization_available": False,
                    }
                if event_id:
                    event["event_id"] = event_id
                    event["source_event_key"] = event_id
                self.enqueue_events([event])

    def _sync_pending_frames(self) -> None:
        if not self.analysis_run_id:
            raise DatabaseSyncError("Cannot upload frames before an analysis run exists.")
        while self.pending_frames:
            batch = self.pending_frames[: self.batch_frames]
            _, result = self._request(
                "POST", f"/analysis-runs/{self.analysis_run_id}/frames/batch", {"frames": batch}
            )
            del self.pending_frames[: len(batch)]
            self.stats["frames_sent"] += len(batch)
            self.stats["detections_received"] += int(result.get("detections_received", 0))
            self.stats["detections_inserted"] += int(result.get("detections_inserted", 0))
            self.stats["track_observations_upserted"] += int(result.get("track_observations_upserted", 0))
            self.stats["zone_occupancy_snapshots_upserted"] += int(result.get("zone_occupancy_snapshots_upserted", 0))

    def _sync_pending_events(self) -> None:
        if not self.analysis_run_id:
            raise DatabaseSyncError("Cannot upload events before an analysis run exists.")
        while self.pending_events:
            batch = self.pending_events[:500]
            _, result = self._request(
                "POST", "/events/batch",
                {"analysis_run_id": self.analysis_run_id, "events": batch},
            )
            mapping = result.get("event_id_map") or {}
            self.event_id_map.update({str(key): str(value) for key, value in mapping.items()})
            self.stats["events_received"] += int(result.get("received", len(batch)))
            self.stats["events_inserted"] += int(result.get("inserted", 0))
            self.stats["events_duplicates_ignored"] += int(result.get("duplicates_ignored", 0))
            sent_keys = {str(item.get("source_event_key") or item.get("event_id")) for item in batch}
            del self.pending_events[: len(batch)]
            self._queued_event_keys.difference_update(sent_keys)
            missing = sent_keys - set(self.event_id_map)
            if missing:
                raise DatabaseSyncError(
                    "The events API did not return database IDs for source event keys: "
                    + ", ".join(sorted(missing)[:10])
                )

    def _sync_one_alert(self, alert: dict[str, Any]) -> None:
        source_event_ids = list(dict.fromkeys(
            str(value) for value in alert.get("related_event_ids", []) if value
        ))
        database_event_ids = [self.event_id_map[value] for value in source_event_ids if value in self.event_id_map]
        if len(database_event_ids) != len(source_event_ids) or not database_event_ids:
            missing = sorted(set(source_event_ids) - set(self.event_id_map))
            raise DatabaseSyncError(
                f"Cannot link alert {alert.get('alert_id')} before all source events are stored. Missing: {missing[:10]}"
            )
        raw_key = alert.get("_deduplication_key") or [alert.get("alert_type"), alert.get("alert_id")]
        key_text = json.dumps(raw_key, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
        dedup_key = hashlib.sha256(key_text.encode("utf-8")).hexdigest()
        status_priority = str(alert.get("priority") or "MEDIUM").lower()
        if status_priority not in {"low", "medium", "high", "critical"}:
            status_priority = "medium"
        printable_details = {key: value for key, value in alert.items() if not str(key).startswith("_")}
        printable_details["database_event_ids"] = database_event_ids
        payload = {
            "analysis_run_id": self.analysis_run_id,
            "related_event_ids": list(dict.fromkeys(database_event_ids)),
            "title": str(alert.get("alert_title") or alert.get("alert_type") or "Security Alert")[:200],
            "description": str(alert.get("cause") or alert.get("alert_title") or "Security event requires review."),
            "cause": str(alert.get("cause") or "Source detector generated an alert."),
            "priority": status_priority,
            "deduplication_key": dedup_key,
            "details": _json_safe(printable_details),
            "explanation_version": "m8-detailed-alerts-1.0",
            "changed_by": "system",
        }
        _, result = self._request("POST", "/alerts", payload, expected_statuses={200, 201})
        saved_alert = result.get("alert") or {}
        database_alert_id = str(saved_alert.get("id") or "")
        if not database_alert_id:
            raise DatabaseSyncError(f"Alert API did not return an ID for alert {alert.get('alert_id')}.")
        local_alert_id = str(alert.get("alert_id"))
        self.alert_id_map[local_alert_id] = database_alert_id
        self.stats["alerts_synced"] += 1
        self._sync_alert_evidence(alert, database_alert_id)

    def _sync_alert_evidence(self, alert: dict[str, Any], database_alert_id: str) -> None:
        local_alert_id = str(alert.get("alert_id"))
        for occurrence in alert.get("occurrences", []):
            evidence = occurrence.get("evidence") or {}
            snapshot_path = evidence.get("event_frame_snapshot")
            if not snapshot_path or not Path(snapshot_path).is_file():
                continue
            source_event_id = str(occurrence.get("event_id") or "")
            frame_info = occurrence.get("occurred_at_video") or {}
            frame_index = frame_info.get("frame_index_zero_based")
            timestamp = frame_info.get("timestamp_seconds")
            video_timestamp_ms = int(round(float(timestamp) * 1000)) if timestamp is not None else None
            storage_key = self._storage_key(snapshot_path)
            link_key = (local_alert_id, source_event_id, storage_key)
            if link_key in self._linked_evidence:
                continue
            asset_id = self.register_media_asset(
                path=snapshot_path,
                asset_type="alert_frame",
                frame_index=frame_index,
                video_timestamp_ms=video_timestamp_ms,
                metadata={
                    "local_alert_id": local_alert_id,
                    "source_event_id": source_event_id,
                    "evidence_role": "event_frame_snapshot",
                },
            )
            if not asset_id:
                continue
            self._request("POST", f"/alerts/{database_alert_id}/evidence", {
                "media_asset_id": asset_id,
                "evidence_role": "event_frame_snapshot",
            })
            database_event_id = self.event_id_map.get(source_event_id)
            if database_event_id:
                self._request("POST", f"/events/{database_event_id}/evidence", {
                    "media_asset_id": asset_id,
                    "evidence_role": "event_frame_snapshot",
                })
            self._linked_evidence.add(link_key)

    def sync_alerts(self, alerts: list[dict[str, Any]]) -> None:
        self.enqueue_anomaly_alert_events(alerts)
        self._sync_pending_events()
        for alert in alerts or []:
            signature_payload = {
                "updated_at_utc": alert.get("updated_at_utc"),
                "occurrence_count": alert.get("occurrence_count"),
                "priority": alert.get("priority"),
                "last_occurrence": alert.get("last_occurrence_video_time"),
                "related_event_ids": alert.get("related_event_ids", []),
            }
            signature = hashlib.sha256(
                json.dumps(_json_safe(signature_payload), sort_keys=True, default=str).encode("utf-8")
            ).hexdigest()
            local_id = str(alert.get("alert_id"))
            if self._synced_alert_signatures.get(local_id) == signature:
                continue
            self._sync_one_alert(alert)
            self._synced_alert_signatures[local_id] = signature

    def flush(self, alerts: list[dict[str, Any]] | None = None) -> None:
        if self.pending_frames:
            self._sync_pending_frames()
        if self.pending_events:
            self._sync_pending_events()
        if alerts is not None:
            self.sync_alerts(alerts)

    def sync_track_summaries(self, track_registry: dict, track_metadata: dict[tuple[str, int], dict[str, Any]]) -> None:
        if not self.analysis_run_id:
            return
        records = []
        for (class_name, tracker_id), summary in track_registry.items():
            metadata = track_metadata.get((class_name, tracker_id), {})
            records.append({
                "tracker_track_id": int(tracker_id),
                "class_name": str(class_name),
                "source_model": str(metadata.get("source_model") or "coco"),
                "first_seen_frame": int(summary["first_frame"]),
                "last_seen_frame": int(summary["last_frame"]),
                "first_seen_video_ms": int(round(float(summary["first_timestamp"]) * 1000)),
                "last_seen_video_ms": int(round(float(summary["last_timestamp"]) * 1000)),
                "best_registration_number": metadata.get("registration_number"),
                "best_ocr_confidence": metadata.get("ocr_confidence"),
                "summary": {
                    "observations": int(summary.get("observations", 0)),
                    "first_timestamp_sec": float(summary["first_timestamp"]),
                    "last_timestamp_sec": float(summary["last_timestamp"]),
                },
            })
        if records:
            self._request("POST", f"/analysis-runs/{self.analysis_run_id}/tracks/summary", {"tracks": records})

    def register_run_outputs(
        self,
        *,
        output_video: Path,
        tracking_jsonl: Path,
        detections_csv: Path,
        events_jsonl: Path,
        anomaly_report: Path | None,
        alerts_json: Path | None,
        alerts_jsonl: Path | None,
        width: int,
        height: int,
    ) -> None:
        candidates = [
            (output_video, "annotated_video"),
            (tracking_jsonl, "tracking_jsonl"),
            (detections_csv, "detection_csv"),
            (events_jsonl, "events_jsonl"),
            (anomaly_report, "anomaly_report"),
            (alerts_json, "other"),
            (alerts_jsonl, "other"),
        ]
        for path, asset_type in candidates:
            if path and Path(path).is_file():
                self.register_media_asset(
                    path=path,
                    asset_type=asset_type,
                    width=width if asset_type == "annotated_video" else None,
                    height=height if asset_type == "annotated_video" else None,
                    metadata={"storage_mode": "local_filesystem", "generated_by": "m9.4"},
                )

    def complete_run(self, summary: dict[str, Any]) -> None:
        if not self.analysis_run_id:
            return
        self._request("PATCH", f"/analysis-runs/{self.analysis_run_id}/status", {
            "status": "completed",
            "summary": _json_safe(summary),
        })

    def fail_run(self, error: Exception) -> None:
        if not self.analysis_run_id:
            return
        message = f"{type(error).__name__}: {error}"[:4000]
        try:
            self._request("PATCH", f"/analysis-runs/{self.analysis_run_id}/status", {
                "status": "failed",
                "error_code": type(error).__name__[:100],
                "error_message": message,
            })
        except Exception as sync_error:
            print(f"[DB SYNC] WARNING: could not mark run failed: {sync_error}")

    def statistics(self) -> dict[str, Any]:
        return {
            "enabled": True,
            "analysis_run_id": self.analysis_run_id,
            **self.stats,
            "pending_frames": len(self.pending_frames),
            "pending_events": len(self.pending_events),
        }
