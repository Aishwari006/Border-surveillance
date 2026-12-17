import csv
import json
import time
from collections import Counter

import cv2

from camera_registry import CameraRegistry
from crowd_analyzer import CrowdAnalyzer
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


def _load_camera_configuration(frame_width, frame_height):
    registry = CameraRegistry(CAMERA_CONFIG_DIR)
    camera = registry.get_camera(CAMERA_ID)

    if camera is None:
        raise RuntimeError(
            f"Camera {CAMERA_ID} is not registered. "
            "Run camera_zone_editor.py first to register the camera "
            "and configure its zones."
        )

    if not camera.get("enabled", True):
        raise RuntimeError(f"Camera {CAMERA_ID} is disabled in the registry.")

    registered_ratio = camera["frame_width"] / camera["frame_height"]
    current_ratio = frame_width / frame_height

    if abs(registered_ratio - current_ratio) > 0.01:
        raise ValueError(
            f"Video aspect ratio ({frame_width}x{frame_height}) does not match "
            f"the registered calibration for {CAMERA_ID} "
            f"({camera['frame_width']}x{camera['frame_height']}). "
            "Recalibrate the zones or select the correct camera_id."
        )

    zone_manager = ZoneManager(CAMERA_CONFIG_DIR)
    zone_config = zone_manager.get_config(CAMERA_ID)
    return camera, zone_config


def process_video(coco_model, plate_model, face_model, ocr, anomaly_pipeline):
    if not VIDEO_PATH.is_file():
        raise FileNotFoundError(f"Video not found: {VIDEO_PATH}")

    # Run the two-stage anomaly detection pipeline on the original video.
    # Stage 2 (VideoMAE) runs only if Stage 1 flags the video as suspicious.
    anomaly_report = anomaly_pipeline.process_video(
        VIDEO_PATH,
        output_dir=ANOMALY_OUTPUT_DIR
    )

    cap = cv2.VideoCapture(str(VIDEO_PATH))
    if not cap.isOpened():
        raise RuntimeError(f"Unable to open video: {VIDEO_PATH}")

    fps = cap.get(cv2.CAP_PROP_FPS)
    width = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH))
    height = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
    total_frames = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))

    if fps <= 0 or width <= 0 or height <= 0:
        cap.release()
        raise RuntimeError("Invalid video metadata.")

    camera, zone_config = _load_camera_configuration(width, height)
    zones = [zone for zone in zone_config["zones"] if zone.get("enabled", True)]

    print(f"Camera: {camera['camera_id']} - {camera['name']}")
    print(f"Loaded camera zones: {len(zones)}")
    print(f"Zone configuration version: {zone_config['config_version']}")

    intrusion_detector = IntrusionDetector(
        camera_id=CAMERA_ID,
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
        camera_id=CAMERA_ID,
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
        camera_id=CAMERA_ID,
        zones=zones,
        zone_config_version=zone_config["config_version"],
        default_min_people=CROWD_MIN_PEOPLE,
        default_sustain_seconds=CROWD_SUSTAIN_SECONDS,
        default_reset_below_count=CROWD_RESET_BELOW_COUNT,
    )

    # Report vehicle occupancy, zone dwell, stationary duration and the best
    # OCR result associated with each existing vehicle track.
    vehicle_presence_analyzer = VehiclePresenceAnalyzer(
        camera_id=CAMERA_ID,
        zones=zones,
        max_track_missing_seconds=VEHICLE_PRESENCE_MAX_TRACK_MISSING_SECONDS,
        stationary_speed_threshold_px_per_sec=(
            VEHICLE_PRESENCE_STATIONARY_SPEED_PX_PER_SEC
        ),
        stationary_duration_threshold_seconds=VEHICLE_PRESENCE_STATIONARY_SECONDS,
    )

    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    output_video = OUTPUT_DIR / f"{VIDEO_PATH.stem}_tracked.mp4"
    output_jsonl = OUTPUT_DIR / f"{VIDEO_PATH.stem}_tracking.jsonl"
    output_csv = OUTPUT_DIR / f"{VIDEO_PATH.stem}_tracking.csv"
    output_events_jsonl = OUTPUT_DIR / f"{VIDEO_PATH.stem}_events.jsonl"
    output_summary = OUTPUT_DIR / f"{VIDEO_PATH.stem}_tracks_summary.json"
    output_alerts_json = OUTPUT_DIR / f"{VIDEO_PATH.stem}_alerts.json"
    output_alerts_jsonl = OUTPUT_DIR / f"{VIDEO_PATH.stem}_alerts.jsonl"
    alert_evidence_dir = OUTPUT_DIR / f"{VIDEO_PATH.stem}_alert_evidence"

    alert_manager = AlertManager(
        output_json_path=output_alerts_json,
        output_jsonl_path=output_alerts_jsonl,
        evidence_dir=alert_evidence_dir,
        deduplication_window_seconds=120.0,
        print_alerts=True,
    )

    # The anomaly report is video-level. The report provides classifier scores
    # and the analysed video interval, but the current VideoMAE code does not
    # localize a crime prediction to an individual frame.
    alert_manager.ingest_anomaly_report(
        anomaly_report,
        context={
            "camera": camera,
            "camera_id": CAMERA_ID,
            "video_path": VIDEO_PATH,
            "fps": fps,
            "total_frames": total_frames,
            "frame_width": width,
            "frame_height": height,
            "video_stride": VIDEO_STRIDE,
        },
    )

    writer = cv2.VideoWriter(
        str(output_video),
        cv2.VideoWriter_fourcc(*"mp4v"),
        fps / VIDEO_STRIDE,
        (width, height),
    )
    if not writer.isOpened():
        cap.release()
        raise RuntimeError("Unable to create output video.")

    reset_tracking_state()
    class_counts = Counter()
    total_detections = 0
    matched_plates = 0
    frame_index = 0
    processed_frames = 0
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
                        "camera_id": CAMERA_ID,
                        "video_path": VIDEO_PATH,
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
                    "camera_id": CAMERA_ID,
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

                # Export intrusion, loitering and crowd events together exactly once.
                for event in all_frame_events:
                    events_file.write(json.dumps(event, ensure_ascii=False) + "\n")

                for item in all_detections:
                    x1, y1, x2, y2 = item["bbox_xyxy"]
                    csv_writer.writerow({
                        "camera_id": CAMERA_ID,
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

    finally:
        cap.release()
        writer.release()
        # Persist one current JSON/JSONL record per alert, including all grouped
        # occurrences and evidence references.
        alert_manager.save()

    elapsed = time.perf_counter() - start_time
    average_fps = processed_frames / max(elapsed, 1e-9)
    track_records = list(track_registry.values())
    event_statistics = intrusion_detector.get_statistics()
    loitering_statistics = loitering_detector.get_statistics()
    crowd_statistics = crowd_analyzer.get_statistics()
    vehicle_presence_statistics = vehicle_presence_analyzer.get_statistics()
    temporal_statistics = {
        "active_tracks_at_end": temporal_analyzer.get_active_track_count(),
        "measurement_units": "image_pixels",
    }

    summary = {
        "camera_id": CAMERA_ID,
        "camera_name": camera["name"],
        "zone_config_version": zone_config["config_version"],
        "video": str(VIDEO_PATH),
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

    print("\n" + "=" * 55)
    print("VIDEO ANALYSIS COMPLETED")
    print("=" * 55)
    print("Camera:", CAMERA_ID)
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
