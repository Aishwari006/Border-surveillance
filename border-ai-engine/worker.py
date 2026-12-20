"""Local AI worker for videos uploaded through the deployed dashboard.

Run this on the laptop that should perform inference, from this directory:
    python worker.py
The worker connects to the configured deployed API, downloads queued videos,
loads local models once, and uploads analysis results/evidence through the API.
PyTorch/Ultralytics use CUDA when available; otherwise they run on CPU.
TensorFlow is intentionally kept on CPU by this worker.
"""
from __future__ import annotations

import os
import threading
import time
from pathlib import Path
from typing import Any

# Match the current main.py device policy: TensorFlow stays on CPU; PyTorch/YOLO
# remains free to use the configured CUDA device.
import tensorflow as tf

tf.config.set_visible_devices([], "GPU")

from config import PROJECT_ROOT  # noqa: E402
from model_loader import load_models  # noqa: E402
from plate_ocr import PlateOCR  # noqa: E402
from video_pipeline import process_video  # noqa: E402
from worker_client import WorkerAPIClient  # noqa: E402


class HeartbeatThread(threading.Thread):
    def __init__(self, client: WorkerAPIClient, state: dict[str, Any], lock: threading.Lock,
                 device_info: dict[str, Any], interval_seconds: float = 10.0):
        super().__init__(daemon=True)
        self.client = client
        self.state = state
        self.lock = lock
        self.device_info = device_info
        self.interval_seconds = interval_seconds
        self.stop_event = threading.Event()

    def run(self) -> None:
        while not self.stop_event.wait(self.interval_seconds):
            with self.lock:
                status = self.state.get("status", "idle")
                run_id = self.state.get("run_id")
            try:
                self.client.heartbeat(status, run_id, self.device_info)
            except Exception as exc:
                print(f"[WORKER] Heartbeat warning: {exc}")

    def stop(self) -> None:
        self.stop_event.set()


def _device_info() -> dict[str, Any]:
    result: dict[str, Any] = {"framework": "PyTorch + TensorFlow CPU", "tensorflow_gpu_disabled": True}
    try:
        import torch
        result["pytorch_version"] = torch.__version__
        result["cuda_available"] = bool(torch.cuda.is_available())
        if torch.cuda.is_available():
            result["cuda_device_name"] = torch.cuda.get_device_name(0)
            result["cuda_device_index"] = 0
    except Exception as exc:
        result["torch_device_check_error"] = str(exc)
    return result


def run_worker(poll_interval_seconds: float = 4.0) -> None:
    client = WorkerAPIClient(PROJECT_ROOT)
    device_info = _device_info()
    state = {"status": "busy", "run_id": None}
    lock = threading.Lock()
    heartbeat = HeartbeatThread(client, state, lock, device_info)

    print("=" * 68)
    print("BORDER SURVEILLANCE · LOCAL AI WORKER")
    print("Worker ID:", client.worker_id)
    print("Device:", device_info)
    print("Loading local detection, anomaly and OCR models once...")
    print("=" * 68)

    client.heartbeat("busy", None, {**device_info, "state": "loading_models"})
    coco_model, plate_model, face_model, anomaly_pipeline = load_models()
    ocr = PlateOCR()
    heartbeat.start()

    print("[WORKER] Models and OCR are ready. Waiting for uploaded videos.")
    with lock:
        state["status"] = "idle"
    client.heartbeat("idle", None, {**device_info, "state": "ready"})

    inbox = PROJECT_ROOT / "worker_inbox"
    inbox.mkdir(parents=True, exist_ok=True)

    while True:
        job = None
        try:
            with lock:
                state["status"] = "idle"
                state["run_id"] = None
            client.heartbeat("idle", None, {**device_info, "state": "waiting_for_job"})
            job = client.claim_next_job()
            if not job:
                time.sleep(poll_interval_seconds)
                continue

            run_id = str(job["analysis_run_id"])
            with lock:
                state["status"] = "busy"
                state["run_id"] = run_id
            client.heartbeat("busy", run_id, {**device_info, "state": "downloading_video"})

            filename = Path(job.get("source_video_filename") or "uploaded_video.mp4").name
            local_video = inbox / run_id / filename
            client.update_step(
                run_id, "download_source", title="Download uploaded video to GPU worker",
                step_order=3, status="running", message="Transferring the uploaded source video to the inference worker.",
                progress_percent=0,
            )
            client.download_source_video(run_id, local_video)
            client.update_step(
                run_id, "download_source", title="Download uploaded video to GPU worker",
                step_order=3, status="completed", message=f"Downloaded {local_video.stat().st_size:,} bytes.",
                progress_percent=100, details={"local_worker_path": str(local_video),
                                                "size_bytes": local_video.stat().st_size},
            )
            client.heartbeat("busy", run_id, {**device_info, "state": "processing_video"})

            print(f"[WORKER] Processing {filename} for camera {job['camera_key']} (run {run_id}).")
            process_video(
                coco_model, plate_model, face_model, ocr, anomaly_pipeline,
                video_path=local_video,
                camera_key=job["camera_key"],
                camera_record=job.get("camera"),
                zone_config_data=job.get("zone_config"),
                existing_analysis_run_id=run_id,
                worker_id=client.worker_id,
            )
            print(f"[WORKER] Completed analysis run {run_id}.")
        except KeyboardInterrupt:
            print("[WORKER] Shutdown requested.")
            break
        except Exception as exc:
            print(f"[WORKER] Job failed: {type(exc).__name__}: {exc}")
            if job and job.get("analysis_run_id"):
                client.mark_run_failed(str(job["analysis_run_id"]), exc)
        finally:
            if job and job.get("analysis_run_id"):
                run_folder = inbox / str(job["analysis_run_id"])
                # The source remains safely stored in the API upload volume.
                # Remove only this worker's temporary download after the run.
                try:
                    if run_folder.exists():
                        for path in run_folder.iterdir():
                            if path.is_file():
                                path.unlink(missing_ok=True)
                        run_folder.rmdir()
                except OSError as cleanup_error:
                    print(f"[WORKER] Temporary download cleanup warning: {cleanup_error}")
            with lock:
                state["status"] = "idle"
                state["run_id"] = None
            try:
                client.heartbeat("idle", None, {**device_info, "state": "ready"})
            except Exception as heartbeat_error:
                print(f"[WORKER] Idle heartbeat warning: {heartbeat_error}")

    heartbeat.stop()
    try:
        client.heartbeat("offline", None, device_info)
    except Exception:
        pass


if __name__ == "__main__":
    run_worker()
