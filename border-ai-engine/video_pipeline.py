import csv
import hashlib
import json
import time
from collections import Counter
from pathlib import Path

import cv2

from camera_registry import CameraRegistry
from crowd_analyzer import CrowdAnalyzer
from database_sync import DatabaseSyncClient
from alert_manager import AlertManager
from event_visualization import draw_event_annotations
from face_detection import detect_faces
from intrusion_detector import IntrusionDetector
from loitering_detector import LoiteringDetector
from temporal_analyzer import TemporalAnalyzer
from vehicle_presence_analyzer import VehiclePresenceAnalyzer
from zone_manager import ZoneManager
from zone_visualization import (
    draw_zones,
    draw_restricted_zone_objects,
    draw_zone_occupancy,
)

from config import (
    VIDEO_PATH,
    OUTPUT_DIR,
    CAMERA_CONFIG_DIR,
    CAMERA_ID,
    COCO_CONF,
    PLATE_CONF,
    IOU_THRESHOLD,
    IMAGE_SIZE,
    DEVICE,
    TRACKER,
    TRACK_CLASS_IDS,
    VIDEO_STRIDE,
    ZONE_BOUNDARY_HYSTERESIS_PX,
    ZONE_TRACK_MAX_MISSING_SECONDS,
    UNTRACKED_ZONE_PRESENCE_COOLDOWN_SECONDS,
    TEMPORAL_STATIONARY_SPEED_THRESHOLD_PX_PER_SEC,
    TEMPORAL_HISTORY_WINDOW_SECONDS,
    LOITERING_THRESHOLD_SECONDS,
    STATIONARY_VEHICLE_THRESHOLD_SECONDS,
    CROWD_MIN_PEOPLE,
    CROWD_SUSTAIN_SECONDS,
    CROWD_RESET_BELOW_COUNT,
    VEHICLE_PRESENCE_MAX_TRACK_MISSING_SECONDS,
    VEHICLE_PRESENCE_STATIONARY_SPEED_PX_PER_SEC,
    VEHICLE_PRESENCE_STATIONARY_SECONDS,
    ANOMALY_OUTPUT_DIR,
    PROJECT_ROOT,
    COCO_MODEL_PATH,
    PLATE_MODEL_PATH,
    FACE_MODEL_PATH,
    BINARY_MODEL_PATH,
    ANOMALY_MODEL_PATH,
    FACE_CONF,
    FACE_IOU_THRESHOLD,
    FACE_IMAGE_SIZE,
)
from detection import (
    extract_tracked_objects,
    extract_plate_detections,
    recognize_detected_plates,
)
from tracking import (
    associate_plates_with_vehicles,
    update_track_history,
    track_registry,
    reset_tracking_state,
)
from visualization import draw_detections


def _checkpoint_sha256(path: Path) -> str | None:
    """Return a checkpoint digest for provenance without loading model weights."""
    path = Path(path)
    if not path.is_file():
        return None
    digest = hashlib.sha256()
    with path.open("rb") as file:
        for chunk in iter(lambda: file.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _class_names(model) -> dict[str, str]:
    names = getattr(model, "names", None)
    if isinstance(names, dict):
        return {str(key): str(value) for key, value in names.items()}
    if isinstance(names, (list, tuple)):
        return {str(index): str(value) for index, value in enumerate(names)}
    return {}


def _build_model_manifest(coco_model, anomaly_pipeline) -> list[dict]:
    """Describe the exact local checkpoints and inference settings for this run."""
    videomae_labels = {}
    videomae_config_path = ANOMALY_MODEL_PATH.parent / "config.json"
    if videomae_config_path.is_file():
        try:
            with videomae_config_path.open("r", encoding="utf-8") as config_file:
                videomae_config = json.load(config_file)
            raw_labels = videomae_config.get("id2label", {})
            if isinstance(raw_labels, dict):
                videomae_labels = {str(key): str(value) for key, value in raw_labels.items()}
        except (OSError, json.JSONDecodeError):
            videomae_labels = {}

    models = [
        {
            "model_key": "coco_yolo26_detector",
            "model_name": "YOLO26n COCO object detector and tracker",
            "model_role": "object_detector_tracker",
            "task": "object_detection_tracking",
            "framework": "ultralytics_pytorch",
            "weights_path": COCO_MODEL_PATH,
            "class_catalog": {
                "global_class_ids": list(range(80)),
                "labels": _class_names(coco_model),
            },
            "inference_config": {
                "confidence": COCO_CONF,
                "iou_threshold": IOU_THRESHOLD,
                "image_size": IMAGE_SIZE,
                "tracker": TRACKER,
                "track_class_ids": TRACK_CLASS_IDS,
            },
        },
        {
            "model_key": "license_plate_detector",
            "model_name": "Custom YOLO26 license-plate detector",
            "model_role": "license_plate_detector",
            "task": "license_plate_detection",
            "framework": "ultralytics_pytorch",
            "weights_path": PLATE_MODEL_PATH,
            "class_catalog": {"80": "license_plate"},
            "inference_config": {
                "confidence": PLATE_CONF,
                "iou_threshold": IOU_THRESHOLD,
                "image_size": IMAGE_SIZE,
            },
        },
        {
            "model_key": "face_detector",
            "model_name": "Custom face detector",
            "model_role": "face_detector",
            "task": "face_detection",
            "framework": "ultralytics_pytorch",
            "weights_path": FACE_MODEL_PATH,
            "class_catalog": {"81": "face"},
            "inference_config": {
                "confidence": FACE_CONF,
                "iou_threshold": FACE_IOU_THRESHOLD,
                "image_size": FACE_IMAGE_SIZE,
            },
        },
        {
            "model_key": "binary_video_classifier",
            "model_name": "Binary NORMAL/SUSPICIOUS video classifier",
            "model_role": "binary_anomaly_classifier",
            "task": "binary_video_classification",
            "framework": "tensorflow_keras",
            "weights_path": BINARY_MODEL_PATH,
            "class_catalog": {"outputs": ["normal_score", "suspicious_score"]},
            "inference_config": {
                "sampled_frames": 16,
                "frame_size": [224, 224],
                "decision_threshold": float(anomaly_pipeline.binary_classifier.threshold),
            },
        },
        {
            "model_key": "videomae_14_class_classifier",
            "model_name": "VideoMAE UCF-Crime 14-class classifier",
            "model_role": "crime_event_classifier",
            "task": "14_class_video_classification",
            "framework": "pytorch_transformers",
            "weights_path": ANOMALY_MODEL_PATH,
            "class_catalog": videomae_labels,
            "inference_config": {
                "sampled_frames_per_clip": 16,
                "frame_size": [224, 224],
            },
        },
        {
            "model_key": "binary_resnet50_feature_extractor",
            "model_name": "ResNet50 ImageNet feature extractor",
            "model_role": "binary_classifier_feature_extractor",
            "task": "video_frame_feature_extraction",
            "framework": "tensorflow_keras_applications",
            "weights_path": None,
            "model_version_override": "imagenet-pretrained",
            "class_catalog": {},
            "inference_config": {
                "input_frame_size": [224, 224],
                "pooling": "avg",
                "feature_dimensions": 2048,
            },
        },
    ]

    manifest = []
    for item in models:
        checkpoint_value = item.pop("weights_path")
        override_version = item.pop("model_version_override", None)
        checkpoint = Path(checkpoint_value) if checkpoint_value is not None else None
        sha256 = _checkpoint_sha256(checkpoint) if checkpoint is not None else None
        # Local checkpoints are content-addressed. The ResNet50 feature
        # extractor uses the framework's ImageNet weights, not a local .pt file.
        version = (
            override_version
            or (f"sha256-{sha256}" if sha256 else f"unavailable-{checkpoint.name}"[:80])
        )
        manifest.append({
            **item,
            "model_version": version,
            "weights_filename": checkpoint.name if checkpoint is not None else None,
            "weights_sha256": sha256,
        })
    return manifest


def _build_run_config() -> dict:
    return {
        "video_stride": VIDEO_STRIDE,
        "coco_confidence": COCO_CONF,
        "plate_confidence": PLATE_CONF,
        "iou_threshold": IOU_THRESHOLD,
        "image_size": IMAGE_SIZE,
        "device": str(DEVICE),
        "tracker": TRACKER,
        "track_class_ids": TRACK_CLASS_IDS,
        "zone_boundary_hysteresis_px": ZONE_BOUNDARY_HYSTERESIS_PX,
        "zone_track_max_missing_seconds": ZONE_TRACK_MAX_MISSING_SECONDS,
        "temporal_stationary_speed_threshold_px_per_sec": TEMPORAL_STATIONARY_SPEED_THRESHOLD_PX_PER_SEC,
        "temporal_history_window_seconds": TEMPORAL_HISTORY_WINDOW_SECONDS,
        "loitering_threshold_seconds": LOITERING_THRESHOLD_SECONDS,
        "stationary_vehicle_threshold_seconds": STATIONARY_VEHICLE_THRESHOLD_SECONDS,
        "crowd_min_people": CROWD_MIN_PEOPLE,
        "crowd_sustain_seconds": CROWD_SUSTAIN_SECONDS,
        "crowd_reset_below_count": CROWD_RESET_BELOW_COUNT,
        "vehicle_presence_stationary_seconds": VEHICLE_PRESENCE_STATIONARY_SECONDS,
    }


def _load_camera_configuration(
    frame_width,
    frame_height,
    camera_id=None,
    *,
    camera_record=None,
    zone_config_data=None,
):
    """Load the pinned DB configuration for dashboard jobs or legacy JSON for manual runs.

    PostgreSQL is authoritative for dashboard uploads. Local CameraRegistry and
    ZoneManager remain only as a compatibility path for direct main.py execution.
    """
    selected_camera_id = str(camera_id or (camera_record or {}).get("camera_key") or CAMERA_ID)

    if camera_record is not None and zone_config_data is not None:
        camera = {
            "camera_id": str(camera_record.get("camera_key") or selected_camera_id),
            "name": str(camera_record.get("name") or selected_camera_id),
            "location": str(camera_record.get("location") or ""),
            "description": str(camera_record.get("description") or ""),
            "frame_width": camera_record.get("frame_width"),
            "frame_height": camera_record.get("frame_height"),
            "fps": camera_record.get("fps"),
            "enabled": bool(camera_record.get("enabled", True)),
        }
        zone_config = dict(zone_config_data)
        zone_config.setdefault("camera_id", selected_camera_id)
    else:
        registry = CameraRegistry(CAMERA_CONFIG_DIR)
        camera = registry.get_camera(selected_camera_id)
        if camera is None:
            raise RuntimeError(
                f"Camera {selected_camera_id} is not registered. "
                "Register and configure this camera in the dashboard first, "
                "or use camera_zone_editor.py for legacy manual setup."
            )
        zone_config = ZoneManager(CAMERA_CONFIG_DIR).get_config(selected_camera_id)

    if not camera.get("enabled", True):
        raise RuntimeError(f"Camera {selected_camera_id} is disabled.")

    registered_width = camera.get("frame_width")
    registered_height = camera.get("frame_height")
    if not registered_width or not registered_height:
        raise RuntimeError(
            f"Camera {selected_camera_id} has no valid calibration dimensions. "
            "Recalibrate it from Cameras & Zones."
        )

    registered_ratio = float(registered_width) / float(registered_height)
    current_ratio = float(frame_width) / float(frame_height)
    if abs(registered_ratio - current_ratio) > 0.01:
        raise ValueError(
            f"Video aspect ratio ({frame_width}x{frame_height}) does not match "
            f"the registered calibration for {selected_camera_id} "
            f"({registered_width}x{registered_height}). "
            "Recalibrate this camera or select the correct camera."
        )

    if zone_config.get("camera_id") != selected_camera_id:
        raise RuntimeError(
            f"Zone configuration camera ID {zone_config.get('camera_id')} does not "
            f"match selected camera {selected_camera_id}."
        )
    if not isinstance(zone_config.get("zones"), list):
        raise RuntimeError("The saved camera zone configuration is invalid.")
    return camera, zone_config


def process_video(
    coco_model,
    plate_model,
    face_model,
    ocr,
    anomaly_pipeline,
    *,
    video_path: Path | str | None = None,
    camera_key: str | None = None,
    camera_record: dict | None = None,
    zone_config_data: dict | None = None,
    existing_analysis_run_id: str | None = None,
    worker_id: str | None = None,
):
    """Process a local video, optionally attached to a dashboard-uploaded run."""
    selected_video_path = Path(video_path or VIDEO_PATH).resolve()
    selected_camera_id = str(camera_key or (camera_record or {}).get("camera_key") or CAMERA_ID)
    if not selected_video_path.is_file():
        raise FileNotFoundError(f"Video not found: {selected_video_path}")

    cap = cv2.VideoCapture(str(selected_video_path))
    if not cap.isOpened():
        raise RuntimeError(f"Unable to open video: {selected_video_path}")

    fps = cap.get(cv2.CAP_PROP_FPS)
    width = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH))
    height = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
    total_frames = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))

    if fps <= 0 or width <= 0 or height <= 0:
        cap.release()
        raise RuntimeError("Invalid video metadata.")

    camera, zone_config = _load_camera_configuration(
        width, height, selected_camera_id,
        camera_record=camera_record,
        zone_config_data=zone_config_data,
    )
    zones = [zone for zone in zone_config["zones"] if zone.get("enabled", True)]

    print(f"Camera: {camera['camera_id']} - {camera['name']}")
    print(f"Loaded camera zones: {len(zones)}")
    print(f"Zone configuration version: {zone_config['config_version']}")

    intrusion_detector = IntrusionDetector(
        camera_id=selected_camera_id,
        zones=zones,
        zone_config_version=zone_config["config_version"],
        boundary_hysteresis_px=ZONE_BOUNDARY_HYSTERESIS_PX,
        max_track_missing_seconds=ZONE_TRACK_MAX_MISSING_SECONDS,
        untracked_presence_cooldown_seconds=UNTRACKED_ZONE_PRESENCE_COOLDOWN_SECONDS,
    )

    # Initialize temporal analysis and loitering exactly once for this video.
    # They consume the tracks/detections already produced above; they do not
    # load another model or run additional inference.
    temporal_analyzer = TemporalAnalyzer(
        stationary_speed_threshold_px_per_sec=(
            TEMPORAL_STATIONARY_SPEED_THRESHOLD_PX_PER_SEC
        ),
        history_window_seconds=TEMPORAL_HISTORY_WINDOW_SECONDS,
        max_track_missing_seconds=ZONE_TRACK_MAX_MISSING_SECONDS,
    )

    loitering_detector = LoiteringDetector(
        camera_id=selected_camera_id,
        zones=zones,
        zone_config_version=zone_config["config_version"],
        default_loitering_threshold_seconds=LOITERING_THRESHOLD_SECONDS,
        default_stationary_vehicle_threshold_seconds=(
            STATIONARY_VEHICLE_THRESHOLD_SECONDS
        ),
        stationary_speed_threshold_px_per_sec=(
            TEMPORAL_STATIONARY_SPEED_THRESHOLD_PX_PER_SEC
        ),
        max_track_missing_seconds=ZONE_TRACK_MAX_MISSING_SECONDS,
        boundary_hysteresis_px=ZONE_BOUNDARY_HYSTERESIS_PX,
    )

    # Count unique ByteTrack person IDs per configured polygon and emit a
    # crowd_buildup event only after the threshold persists for the configured
    # duration. This is rule-based analytics; it performs no new inference.
    crowd_analyzer = CrowdAnalyzer(
        camera_id=selected_camera_id,
        zones=zones,
        zone_config_version=zone_config["config_version"],
        default_min_people=CROWD_MIN_PEOPLE,
        default_sustain_seconds=CROWD_SUSTAIN_SECONDS,
        default_reset_below_count=CROWD_RESET_BELOW_COUNT,
    )

    # Report vehicle occupancy, zone dwell, stationary duration and the best
    # OCR result associated with each existing vehicle track.
    vehicle_presence_analyzer = VehiclePresenceAnalyzer(
        camera_id=selected_camera_id,
        zones=zones,
        max_track_missing_seconds=VEHICLE_PRESENCE_MAX_TRACK_MISSING_SECONDS,
        stationary_speed_threshold_px_per_sec=(
            VEHICLE_PRESENCE_STATIONARY_SPEED_PX_PER_SEC
        ),
        stationary_duration_threshold_seconds=VEHICLE_PRESENCE_STATIONARY_SECONDS,
    )

    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    output_video = OUTPUT_DIR / f"{selected_video_path.stem}_tracked.mp4"
    output_jsonl = OUTPUT_DIR / f"{selected_video_path.stem}_tracking.jsonl"
    output_csv = OUTPUT_DIR / f"{selected_video_path.stem}_tracking.csv"
    output_events_jsonl = OUTPUT_DIR / f"{selected_video_path.stem}_events.jsonl"
    output_summary = OUTPUT_DIR / f"{selected_video_path.stem}_tracks_summary.json"
    output_alerts_json = OUTPUT_DIR / f"{selected_video_path.stem}_alerts.json"
    output_alerts_jsonl = OUTPUT_DIR / f"{selected_video_path.stem}_alerts.jsonl"
    alert_evidence_dir = OUTPUT_DIR / f"{selected_video_path.stem}_alert_evidence"

    alert_manager = AlertManager(
        output_json_path=output_alerts_json,
        output_jsonl_path=output_alerts_jsonl,
        evidence_dir=alert_evidence_dir,
        deduplication_window_seconds=120.0,
        print_alerts=True,
    )

    # M9.4: the engine writes to PostgreSQL only through the FastAPI service.
    # When BORDER_DB_SYNC_ENABLED is false (or no API key is configured), the
    # existing local JSONL/CSV workflow continues unchanged.
    db_sync = DatabaseSyncClient.from_project_environment(PROJECT_ROOT)
    model_manifest = _build_model_manifest(coco_model, anomaly_pipeline) if db_sync else []
    if db_sync:
        try:
            if existing_analysis_run_id:
                db_sync.attach_existing_analysis_run(existing_analysis_run_id, worker_id=worker_id)
            if camera_record is None or zone_config_data is None:
                # Legacy/manual main.py path: synchronize local JSON config.
                # Dashboard jobs already use the exact PostgreSQL snapshot pinned
                # to analysis_runs.zone_config_version_id; never overwrite it.
                db_sync.sync_camera_and_zones(camera, zone_config)
            if existing_analysis_run_id:
                db_sync.update_analysis_run_metadata(
                    fps=fps, width=width, height=height, total_frames=total_frames,
                    run_config=_build_run_config(), model_manifest=model_manifest,
                )
            else:
                analysis_run_id = db_sync.create_analysis_run(
                    camera_key=selected_camera_id, video_path=selected_video_path, fps=fps,
                    width=width, height=height, total_frames=total_frames,
                    zone_config_version=zone_config["config_version"],
                    run_config=_build_run_config(), model_manifest=model_manifest,
                )
                print(f"[DB SYNC] Created analysis_run_id={analysis_run_id}")
                db_sync.register_media_asset(
                    path=selected_video_path, asset_type="source_video", width=width, height=height,
                    metadata={"camera_id": selected_camera_id, "source": "video_pipeline"},
                )
            db_sync.update_step(
                "validate_video", title="Validate uploaded video",
                description="Read video metadata and verify the source can be decoded.",
                step_order=4, status="completed", progress_percent=100,
                message=f"Validated {selected_video_path.name}: {total_frames} frames at {fps:.2f} FPS.",
                current_value=total_frames, total_value=total_frames,
            )
            db_sync.register_model_manifest(model_manifest)
            db_sync.update_step(
                "load_camera_zones", title="Load camera and zone configuration",
                description="Load the selected camera and its enabled polygon-zone configuration.",
                step_order=5, status="completed", progress_percent=100,
                message=f"Loaded {len(zones)} enabled zones (configuration version {zone_config['config_version']}).",
                details={"zone_count": len(zones), "zone_config_version": zone_config["config_version"]},
            )
            db_sync.update_step(
                "register_models", title="Register AI model versions",
                description="Record checkpoint hashes, class catalogs and inference settings.",
                step_order=6, status="completed", progress_percent=100,
                message=f"Registered {len(model_manifest)} model components.",
                details={"model_count": len(model_manifest)},
            )
        except Exception as exc:
            cap.release()
            db_sync.fail_run(exc)
            raise

    # Run the two-stage anomaly detection once for this video, after the
    # database analysis_run exists so its complete report can be persisted.
    try:
        def report_anomaly_progress(step_key, title, status, message, progress_percent=0, details=None):
            if db_sync:
                db_sync.update_step(
                    step_key, title=title, description="Two-stage video-level anomaly classification.",
                    step_order=7 if step_key == "binary_screening" else 8,
                    status=status, progress_percent=progress_percent, message=message, details=details or {},
                )

        if db_sync:
            db_sync.update_step(
                "binary_screening", title="Binary anomaly screening",
                description="Run the NORMAL/SUSPICIOUS video classifier.", step_order=7,
                status="running", progress_percent=0, message="Extracting video features and evaluating suspiciousness.",
            )
        anomaly_report = anomaly_pipeline.process_video(
            selected_video_path, output_dir=ANOMALY_OUTPUT_DIR,
            progress_callback=report_anomaly_progress if db_sync else None,
        )
        if db_sync:
            stage2_summary = anomaly_report.get("stage_2_videomae_classification") or {}
            if anomaly_report.get("stage_2_status") == "skipped_normal_video":
                db_sync.update_step(
                    "videomae_classification", title="14-class VideoMAE classification",
                    description="Executed only when Stage 1 predicts SUSPICIOUS.", step_order=8,
                    status="skipped", progress_percent=100,
                    message="Skipped because the binary classifier predicted NORMAL.",
                    details={"stage2_status": "skipped_normal_video"},
                )
            elif stage2_summary and not stage2_summary.get("final_category"):
                db_sync.update_step(
                    "videomae_classification", title="14-class VideoMAE classification",
                    description="Classify suspicious videos into the configured 14 event categories.", step_order=7,
                    status="completed", progress_percent=100, message="Stage 2 classification completed.",
                    details=stage2_summary,
                )
        if db_sync:
            db_sync.save_anomaly_assessment(anomaly_report)
    except Exception as exc:
        cap.release()
        if db_sync:
            db_sync.fail_run(exc)
        raise

    # The anomaly report is video-level. The report provides classifier scores
    # and the analysed video interval, but the current VideoMAE code does not
    # localize a crime prediction to an individual frame.
    alert_manager.ingest_anomaly_report(
        anomaly_report,
        context={
            "camera": camera,
            "camera_id": selected_camera_id,
            "video_path": selected_video_path,
            "fps": fps,
            "total_frames": total_frames,
            "frame_width": width,
            "frame_height": height,
            "video_stride": VIDEO_STRIDE,
        },
    )
    if db_sync:
        try:
            db_sync.flush(alert_manager.alerts)
        except Exception as exc:
            cap.release()
            db_sync.fail_run(exc)
            raise

    expected_processed_frames = max(1, (total_frames + VIDEO_STRIDE - 1) // VIDEO_STRIDE)
    if db_sync:
        db_sync.update_step(
            "frame_analysis", title="Frame-by-frame AI analysis",
            description=("YOLO26 detection and ByteTrack, license-plate detection and OCR, face detection, "
                         "temporal analysis, intrusion/loitering, crowd and vehicle analytics, "
                         "restricted-zone highlighting and alert generation."),
            step_order=9, status="running", progress_percent=0,
            current_value=0, total_value=expected_processed_frames,
            message="Starting frame processing.",
            details={"components": ["YOLO26", "ByteTrack", "license_plate_detection", "ANPR_OCR", "face_detection", "temporal_analysis", "intrusion_detection", "loitering_detection", "crowd_analysis", "vehicle_presence", "alert_management", "video_annotation"]},
        )

    writer = cv2.VideoWriter(
        str(output_video),
        cv2.VideoWriter_fourcc(*"mp4v"),
        fps / VIDEO_STRIDE,
        (width, height),
    )
    if not writer.isOpened():
        cap.release()
        error = RuntimeError("Unable to create output video.")
        if db_sync:
            db_sync.fail_run(error)
        raise error

    reset_tracking_state()
    class_counts = Counter()
    total_detections = 0
    matched_plates = 0
    frame_index = 0
    processed_frames = 0
    track_metadata: dict[tuple[str, int], dict] = {}
    start_time = time.perf_counter()

    csv_fields = [
        "camera_id", "frame_index", "timestamp_sec", "class_name",
        "global_class_id", "confidence", "track_id", "vehicle_track_id",
        "x1", "y1", "x2", "y2", "source_model",
        "registration_number", "ocr_confidence",
    ]

    try:
        with (
            output_jsonl.open("w", encoding="utf-8") as tracking_file,
            output_csv.open("w", newline="", encoding="utf-8") as csv_file,
            output_events_jsonl.open("w", encoding="utf-8") as events_file,
        ):
            csv_writer = csv.DictWriter(csv_file, fieldnames=csv_fields)
            csv_writer.writeheader()

            while True:
                success, frame = cap.read()
                if not success:
                    break

                current_frame = frame_index
                frame_index += 1
                if current_frame % VIDEO_STRIDE != 0:
                    continue

                timestamp = current_frame / fps

                # Existing three-model pipeline: COCO + plate + face + OCR.
                coco_result = coco_model.track(
                    source=frame,
                    persist=True,
                    tracker=TRACKER,
                    classes=TRACK_CLASS_IDS,
                    conf=COCO_CONF,
                    iou=IOU_THRESHOLD,
                    imgsz=IMAGE_SIZE,
                    device=DEVICE,
                    verbose=False,
                )[0]
                objects = extract_tracked_objects(coco_result)

                plate_result = plate_model.predict(
                    source=frame,
                    conf=PLATE_CONF,
                    iou=IOU_THRESHOLD,
                    imgsz=IMAGE_SIZE,
                    device=DEVICE,
                    verbose=False,
                )[0]
                plates = extract_plate_detections(plate_result)

                faces = detect_faces(face_model, frame)
                plates = recognize_detected_plates(frame, plates, ocr)
                plates = associate_plates_with_vehicles(plates, objects)
                update_track_history(objects, current_frame, timestamp)

                # Retain the best OCR observation for each run-scoped vehicle
                # track; this is metadata only and does not alter association.
                for obj in objects:
                    tracker_id = obj.get("track_id")
                    if tracker_id is None:
                        continue
                    key = (str(obj.get("class_name", "unknown")), int(tracker_id))
                    track_metadata.setdefault(key, {"source_model": str(obj.get("source_model") or "coco")})
                for plate in plates:
                    vehicle_track_id = plate.get("vehicle_track_id")
                    vehicle_class = plate.get("associated_vehicle_class")
                    if vehicle_track_id is None or not vehicle_class:
                        continue
                    key = (str(vehicle_class), int(vehicle_track_id))
                    metadata = track_metadata.setdefault(key, {"source_model": "coco"})
                    candidate_text = str(plate.get("registration_number") or "").strip()
                    candidate_conf = float(plate.get("ocr_confidence") or 0.0)
                    previous_conf = float(metadata.get("ocr_confidence") or -1.0)
                    if candidate_text and candidate_conf >= previous_conf:
                        metadata["registration_number"] = candidate_text
                        metadata["ocr_confidence"] = candidate_conf

                # M5: interpret existing detections/tracks against saved camera zones.
                frame_events = intrusion_detector.update(
                    frame_index=current_frame,
                    timestamp_sec=timestamp,
                    frame_shape=frame.shape,
                    objects=objects,
                    plates=plates,
                    faces=faces,
                )
                motion_features = temporal_analyzer.update(
                    objects=objects,
                    timestamp_sec=timestamp
                )

                loitering_events = loitering_detector.update(
                    frame_index=current_frame,
                    timestamp_sec=timestamp,
                    frame_shape=frame.shape,
                    objects=objects,
                    plates=plates,
                    motion_features=motion_features
                )

                # Crowd analysis uses tracked COCO person IDs only, so a
                # detection without a stable track ID is not double-counted.
                crowd_result = crowd_analyzer.update(
                    frame_index=current_frame,
                    timestamp_sec=timestamp,
                    frame_shape=frame.shape,
                    objects=objects,
                )

                # Vehicle occupancy is calculated from the same vehicle tracks
                # and plate-to-vehicle associations already produced above.
                vehicle_presence_result = vehicle_presence_analyzer.update(
                    timestamp_sec=timestamp,
                    frame_shape=frame.shape,
                    objects=objects,
                    plates=plates,
                    motion_features=motion_features,
                )

                all_frame_events = (
                    frame_events + loitering_events + crowd_result["events"]
                )

                # M8: create detailed alerts from newly emitted events. The alert
                # includes the exact event frame/time, camera/zone, trigger cause,
                # subject/track/OCR context, source event payload and a JPEG of
                # the event frame. Repeated matching events are grouped.
                alert_manager.ingest_frame_events(
                    all_frame_events,
                    context={
                        "camera": camera,
                        "camera_id": selected_camera_id,
                        "video_path": selected_video_path,
                        "fps": fps,
                        "total_frames": total_frames,
                        "frame_width": width,
                        "frame_height": height,
                        "video_stride": VIDEO_STRIDE,
                        "frame_index": current_frame,
                        "timestamp_sec": timestamp,
                        "objects": objects,
                        "plates": plates,
                        "faces": faces,
                        "frame_bgr": frame,
                    },
                )

                annotated = draw_zones(frame.copy(), zones)
                annotated = draw_detections(annotated, objects, plates, faces)
                # Red boxes and labels identify any object whose ground-contact
                # point (or face/plate center) lies inside a restricted polygon.
                annotated = draw_restricted_zone_objects(
                    annotated, zones, objects, plates, faces
                )
                annotated = draw_zone_occupancy(
                    annotated,
                    crowd_result["zones"],
                    vehicle_presence_result["zones"],
                )
                # Show intrusion, temporal and sustained crowd events together.
                annotated = draw_event_annotations(annotated, all_frame_events)
                writer.write(annotated)

                all_detections = objects + plates + faces
                for item in all_detections:
                    class_counts[item["class_name"]] += 1
                    if (
                        item["source_model"] == "license_plate"
                        and item.get("vehicle_track_id") is not None
                    ):
                        matched_plates += 1
                total_detections += len(all_detections)

                frame_record = {
                    "camera_id": selected_camera_id,
                    "zone_config_version": zone_config["config_version"],
                    "frame_index": current_frame,
                    "timestamp_sec": timestamp,
                    "tracked_objects": objects,
                    "license_plates": plates,
                    "faces": faces,
                    # Keep the original field for downstream compatibility.
                    "zone_events": frame_events,
                    "loitering_events": loitering_events,
                    "crowd_events": crowd_result["events"],
                    "all_events": all_frame_events,
                    "temporal_features": motion_features,
                    "crowd_analysis": crowd_result["zones"],
                    "vehicle_presence": vehicle_presence_result["zones"],
                }
                tracking_file.write(json.dumps(frame_record, ensure_ascii=False) + "\n")

                # M9.4: queue the same complete frame record and source events
                # for batched persistence through FastAPI. Local exports remain.
                if db_sync:
                    db_sync.enqueue_frame(frame_record)
                    db_sync.enqueue_events(all_frame_events)

                # Export intrusion, loitering and crowd events together exactly once.
                for event in all_frame_events:
                    events_file.write(json.dumps(event, ensure_ascii=False) + "\n")

                for item in all_detections:
                    x1, y1, x2, y2 = item["bbox_xyxy"]
                    csv_writer.writerow({
                        "camera_id": selected_camera_id,
                        "frame_index": current_frame,
                        "timestamp_sec": timestamp,
                        "class_name": item["class_name"],
                        "global_class_id": item["global_class_id"],
                        "confidence": item["confidence"],
                        "track_id": item.get("track_id"),
                        "vehicle_track_id": item.get("vehicle_track_id"),
                        "x1": x1, "y1": y1, "x2": x2, "y2": y2,
                        "source_model": item["source_model"],
                        "registration_number": item.get("registration_number", ""),
                        "ocr_confidence": item.get("ocr_confidence", 0.0),
                    })

                processed_frames += 1
                if db_sync and processed_frames % db_sync.batch_frames == 0:
                    db_sync.flush(alert_manager.alerts)
                if db_sync and (processed_frames % 100 == 0 or processed_frames == expected_processed_frames):
                    percentage = min(100.0, processed_frames / expected_processed_frames * 100.0)
                    db_sync.update_step(
                        "frame_analysis", title="Frame-by-frame AI analysis",
                        description="YOLO26 + ByteTrack + ANPR/OCR + face detection + temporal and zone intelligence.",
                        step_order=9, status="running", progress_percent=percentage,
                        current_value=processed_frames, total_value=expected_processed_frames,
                        message=f"Processed {processed_frames:,} of {expected_processed_frames:,} frames.",
                        details={"processed_frames": processed_frames, "total_frames_to_process": expected_processed_frames,
                                 "detections_seen": total_detections, "alerts_generated": len(alert_manager.alerts)},
                    )

                if processed_frames % 100 == 0:
                    elapsed = time.perf_counter() - start_time
                    processing_fps = processed_frames / max(elapsed, 1e-9)
                    print(
                        f"Processed {processed_frames}/{total_frames} "
                        f"| FPS: {processing_fps:.2f} "
                        f"| Tracks: {len(track_registry)} "
                        f"| Intrusion events: {intrusion_detector.get_statistics()['total_events']} "
                        f"| Loitering/stop events: {loitering_detector.get_statistics()['total_events']} "
                        f"| Crowd events: {crowd_analyzer.get_statistics()['total_events']}"
                    )

    except Exception as exc:
        if db_sync:
            try:
                db_sync.flush(alert_manager.alerts)
            except Exception as sync_error:
                print(f"[DB SYNC] WARNING: final partial-batch flush failed: {sync_error}")
            db_sync.fail_run(exc)
        raise
    finally:
        cap.release()
        writer.release()
        # Persist one current JSON/JSONL record per alert, including all grouped
        # occurrences and evidence references.
        alert_manager.save()

    elapsed = time.perf_counter() - start_time
    average_fps = processed_frames / max(elapsed, 1e-9)
    if db_sync:
        try:
            db_sync.flush(alert_manager.alerts)
            db_sync.sync_track_summaries(track_registry, track_metadata)
        except Exception as exc:
            db_sync.fail_run(exc)
            raise
    track_records = list(track_registry.values())
    event_statistics = intrusion_detector.get_statistics()
    loitering_statistics = loitering_detector.get_statistics()
    crowd_statistics = crowd_analyzer.get_statistics()
    vehicle_presence_statistics = vehicle_presence_analyzer.get_statistics()
    temporal_statistics = {
        "active_tracks_at_end": temporal_analyzer.get_active_track_count(),
        "measurement_units": "image_pixels",
    }

    if db_sync:
        db_sync.update_step(
            "frame_analysis", title="Frame-by-frame AI analysis", step_order=9,
            status="completed", progress_percent=100,
            current_value=processed_frames, total_value=expected_processed_frames,
            message=f"Frame processing completed: {processed_frames:,} frames.",
            details={"processed_frames": processed_frames, "detections": total_detections,
                     "unique_tracks": len(track_registry), "alerts": len(alert_manager.alerts)},
        )
        db_sync.update_step(
            "write_outputs", title="Render annotated video and export reports",
            description="Finalize annotated MP4, tracking JSONL, detections CSV, events and alert reports.",
            step_order=11, status="running", progress_percent=0,
            message="Finalizing video and structured output files.",
        )

    summary = {
        "camera_id": selected_camera_id,
        "camera_name": camera["name"],
        "zone_config_version": zone_config["config_version"],
        "video": str(selected_video_path),
        "device": str(DEVICE),
        "tracker": TRACKER,
        "video_metadata": {
            "fps": fps,
            "width": width,
            "height": height,
            "total_frames": total_frames,
            "processed_frames": processed_frames,
        },
        "statistics": {
            "total_alerts": len(alert_manager.alerts),
            "total_frame_detections": total_detections,
            "unique_tracks": len(track_records),
            "class_detection_counts": dict(class_counts),
            "associated_plate_observations": matched_plates,
            "processing_time_seconds": elapsed,
            "average_processing_fps": average_fps,
            "zone_events": event_statistics,
            "loitering_events": loitering_statistics,
            "crowd_analysis": crowd_statistics,
            "vehicle_presence": vehicle_presence_statistics,
            "temporal_analysis": temporal_statistics,
            "database_sync": db_sync.statistics() if db_sync else {"enabled": False},
        },
        "tracks": track_records,
        "outputs": {
            "video": str(output_video),
            "tracking_jsonl": str(output_jsonl),
            "detections_csv": str(output_csv),
            "events_jsonl": str(output_events_jsonl),
            "alerts_json": str(output_alerts_json),
            "alerts_jsonl": str(output_alerts_jsonl),
            "alert_evidence_dir": str(alert_evidence_dir),
        },
    }

    with output_summary.open("w", encoding="utf-8") as file:
        json.dump(summary, file, indent=4, ensure_ascii=False)

    if db_sync:
        try:
            anomaly_report_path = ANOMALY_OUTPUT_DIR / f"{selected_video_path.stem}_anomaly_analysis.json"
            db_sync.update_step(
                "write_outputs", title="Render annotated video and export reports", step_order=10,
                status="completed", progress_percent=100,
                message="Annotated video and local JSONL/CSV exports are ready.",
                details={"output_video": str(output_video), "tracking_jsonl": str(output_jsonl),
                         "detections_csv": str(output_csv), "events_jsonl": str(output_events_jsonl)},
            )
            db_sync.update_step(
                "persist_results", title="Finalize database records and evidence",
                description="Register output assets, persist final statistics and mark the analysis run complete.",
                step_order=11, status="running", progress_percent=0,
                message="Registering final media assets and summary.",
            )
            db_sync.register_run_outputs(
                output_video=output_video,
                tracking_jsonl=output_jsonl,
                detections_csv=output_csv,
                events_jsonl=output_events_jsonl,
                anomaly_report=anomaly_report_path,
                alerts_json=output_alerts_json,
                alerts_jsonl=output_alerts_jsonl,
                width=width,
                height=height,
            )
            database_stats = db_sync.statistics()
            # The summary file itself is the final media asset registered below.
            # Count that one upcoming registration in the saved run summary.
            if output_summary.is_file():
                database_stats["media_assets_registered"] += 1
            summary["statistics"]["database_sync"] = database_stats
            with output_summary.open("w", encoding="utf-8") as file:
                json.dump(summary, file, indent=4, ensure_ascii=False)
            # Register the summary only after its final contents are written so
            # the stored size and SHA-256 describe the exact final file.
            db_sync.register_media_asset(
                path=output_summary,
                asset_type="summary_json",
                metadata={"storage_mode": "local_filesystem", "generated_by": "m9.4"},
            )
            db_sync.update_step(
                "persist_results", title="Finalize database records and evidence", step_order=11,
                status="completed", progress_percent=100,
                message="All analysis data and output references are persisted.",
                details=db_sync.statistics(),
            )
            db_sync.complete_run(summary)
            print(f"[DB SYNC] Analysis run saved: {db_sync.analysis_run_id}")
        except Exception as exc:
            db_sync.fail_run(exc)
            raise

    print("\n" + "=" * 55)
    print("VIDEO ANALYSIS COMPLETED")
    print("=" * 55)
    print("Camera:", selected_camera_id)
    print("Processed frames:", processed_frames)
    print("Unique COCO tracks:", len(track_records))
    print("Total detections:", total_detections)
    print("Associated plate observations:", matched_plates)
    print("Average FPS:", round(average_fps, 2))
    print("Intrusion/presence events:", event_statistics["total_events"])
    print("Intrusion event breakdown:", event_statistics["event_type_counts"])
    print("Loitering/vehicle-stop events:", loitering_statistics["total_events"])
    print("Crowd-buildup events:", crowd_statistics["total_events"])
    print("Alerts generated:", len(alert_manager.alerts))
    print("Vehicle presence summary:", vehicle_presence_statistics)
    print("Temporal feature tracks still active:", temporal_statistics["active_tracks_at_end"])

    print("\nOutput files:")
    print(output_video)
    print(output_jsonl)
    print(output_csv)
    print(output_events_jsonl)
    print(output_alerts_json)
    print(output_alerts_jsonl)
    print("Alert evidence:", alert_evidence_dir)
    print(output_summary)
