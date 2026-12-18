"""Small HTTP client used by the GPU worker to claim and download analysis jobs."""
from __future__ import annotations

import json
import os
import socket
import time
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen
from typing import Any

from database_sync import _read_env_file, _json_safe


class WorkerClientError(RuntimeError):
    pass


class WorkerAPIClient:
    def __init__(self, project_root: str | Path):
        self.project_root = Path(project_root).resolve()
        env_file = _read_env_file(self.project_root)
        self.api_key = os.environ.get("API_INTERNAL_KEY", env_file.get("API_INTERNAL_KEY", "")).strip()
        self.base_url = os.environ.get(
            "BORDER_API_BASE_URL", env_file.get("BORDER_API_BASE_URL", "http://border-surveillance-api:8000")
        ).rstrip("/")
        self.api_root = f"{self.base_url}/api/v1"
        self.worker_id = os.environ.get("BORDER_WORKER_ID", socket.gethostname())[:120]
        self.worker_name = os.environ.get("BORDER_WORKER_NAME", f"GPU Worker · {self.worker_id}")[:160]
        self.timeout = float(os.environ.get("BORDER_WORKER_API_TIMEOUT_SECONDS", "60"))
        if not self.api_key:
            raise WorkerClientError("API_INTERNAL_KEY is missing from the root .env or environment.")

    def request_json(self, method: str, path: str, payload: dict[str, Any] | None = None) -> Any:
        body = None if payload is None else json.dumps(_json_safe(payload)).encode("utf-8")
        headers = {"Accept": "application/json", "X-API-Key": self.api_key}
        if body is not None:
            headers["Content-Type"] = "application/json"
        request = Request(f"{self.api_root}{path}", data=body, headers=headers, method=method.upper())
        try:
            with urlopen(request, timeout=self.timeout) as response:
                raw = response.read()
                return json.loads(raw.decode("utf-8")) if raw else None
        except HTTPError as exc:
            detail = exc.read().decode("utf-8", errors="replace")
            raise WorkerClientError(f"{method} {path}: HTTP {exc.code}: {detail}") from exc
        except (URLError, TimeoutError, OSError) as exc:
            raise WorkerClientError(f"Could not reach API endpoint {path}: {exc}") from exc

    def heartbeat(self, status: str, current_run_id: str | None, device_info: dict[str, Any], model_manifest=None):
        return self.request_json("POST", "/worker/heartbeat", {
            "worker_id": self.worker_id,
            "name": self.worker_name,
            "status": status,
            "current_analysis_run_id": current_run_id,
            "device_info": device_info,
            "model_manifest": model_manifest or [],
        })

    def claim_next_job(self) -> dict[str, Any] | None:
        result = self.request_json("POST", "/worker/jobs/claim", {"worker_id": self.worker_id})
        return result.get("job") if isinstance(result, dict) else None

    def download_source_video(self, run_id: str, destination: Path) -> Path:
        query = urlencode({"worker_id": self.worker_id})
        url = f"{self.api_root}/worker/jobs/{run_id}/source-video?{query}"
        request = Request(url, headers={"Accept": "application/octet-stream", "X-API-Key": self.api_key})
        destination.parent.mkdir(parents=True, exist_ok=True)
        temporary = destination.with_suffix(destination.suffix + ".part")
        try:
            with urlopen(request, timeout=self.timeout) as response, temporary.open("wb") as output:
                while True:
                    chunk = response.read(1024 * 1024)
                    if not chunk:
                        break
                    output.write(chunk)
            if not temporary.is_file() or temporary.stat().st_size == 0:
                raise WorkerClientError("The API returned an empty source-video download.")
            temporary.replace(destination)
            return destination
        except HTTPError as exc:
            detail = exc.read().decode("utf-8", errors="replace")
            temporary.unlink(missing_ok=True)
            raise WorkerClientError(f"Source video download failed: HTTP {exc.code}: {detail}") from exc
        except Exception:
            temporary.unlink(missing_ok=True)
            raise

    def update_step(self, run_id: str, step_key: str, *, title: str, step_order: int,
                    status: str, message: str, progress_percent: float = 0,
                    details: dict[str, Any] | None = None):
        return self.request_json("PUT", f"/analysis-runs/{run_id}/steps/{step_key}", {
            "title": title,
            "description": "Dashboard upload and GPU-worker orchestration.",
            "step_order": step_order,
            "status": status,
            "progress_percent": progress_percent,
            "message": message,
            "details": details or {},
            "worker_id": self.worker_id,
        })

    def mark_run_failed(self, run_id: str, error: Exception):
        message = f"{type(error).__name__}: {error}"[:4000]
        try:
            self.request_json("PATCH", f"/analysis-runs/{run_id}/status", {
                "status": "failed", "error_code": type(error).__name__[:100], "error_message": message,
            })
            self.update_step(run_id, "worker_failure", title="Processing failed", step_order=99,
                             status="failed", progress_percent=0, message=message,
                             details={"exception_type": type(error).__name__})
        except Exception as update_error:
            print(f"[WORKER] Could not persist failure status: {update_error}")
