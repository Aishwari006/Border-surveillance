import csv
import json
import time
import warnings
from collections import Counter

import cv2

from camera_registry import CameraRegistry
from face_detection import detect_faces
from zone_manager import ZoneManager
from zone_visualization import draw_zones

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

    registered_ratio = (
        camera["frame_width"] / camera["frame_height"]
    )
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


def process_video(coco_model, plate_model, face_model, ocr):
    if not VIDEO_PATH.is_file():
        raise FileNotFoundError(f"Video not found: {VIDEO_PATH}")

    cap = cv2.VideoCapture(str(VIDEO_PATH))

    if not cap.isOpened():
        raise RuntimeError("Unable to open video.")

    fps = cap.get(cv2.CAP_PROP_FPS)
    width = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH))
    height = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
    total_frames = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))

    if fps <= 0 or width <= 0 or height <= 0:
        cap.release()
        raise RuntimeError("Invalid video metadata.")

    camera, zone_config = _load_camera_configuration(width, height)
    zones = [
        zone for zone in zone_config["zones"]
        if zone.get("enabled", True)
    ]

    print(f"Camera: {camera['camera_id']} - {camera['name']}")
    print(f"Loaded camera zones: {len(zones)}")
    print(f"Zone configuration version: {zone_config['config_version']}")

    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

    output_video = OUTPUT_DIR / f"{VIDEO_PATH.stem}_tracked.mp4"
    output_jsonl = OUTPUT_DIR / f"{VIDEO_PATH.stem}_tracking.jsonl"
    output_csv = OUTPUT_DIR / f"{VIDEO_PATH.stem}_tracking.csv"
    output_summary = OUTPUT_DIR / f"{VIDEO_PATH.stem}_tracks_summary.json"

    writer = cv2.VideoWriter(
        str(output_video),
        cv2.VideoWriter_fourcc(*"mp4v"),
        fps / VIDEO_STRIDE,
        (width, height)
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
        "camera_id",
        "frame_index",
        "timestamp_sec",
        "class_name",
        "global_class_id",
        "confidence",
        "track_id",
        "vehicle_track_id",
        "x1", "y1", "x2", "y2",
        "source_model",
        "registration_number",
        "ocr_confidence"
    ]

    try:
        with (
            output_jsonl.open("w", encoding="utf-8") as jf,
            output_csv.open("w", newline="", encoding="utf-8") as cf
        ):
            csv_writer = csv.DictWriter(cf, fieldnames=csv_fields)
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

                # General COCO detection + ByteTrack. TRACK_CLASS_IDS is None
                # by default, so all 80 COCO classes are available to zones.
                coco_result = coco_model.track(
                    source=frame,
                    persist=True,
                    tracker=TRACKER,
                    classes=TRACK_CLASS_IDS,
                    conf=COCO_CONF,
                    iou=IOU_THRESHOLD,
                    imgsz=IMAGE_SIZE,
                    device=DEVICE,
                    verbose=False
                )[0]

                objects = extract_tracked_objects(coco_result)

                # Custom license plate detection
                plate_result = plate_model.predict(
                    source=frame,
                    conf=PLATE_CONF,
                    iou=IOU_THRESHOLD,
                    imgsz=IMAGE_SIZE,
                    device=DEVICE,
                    verbose=False
                )[0]

                plates = extract_plate_detections(plate_result)

                # Face detection
                faces = detect_faces(face_model, frame)

                # OCR on detected plate crops
                plates = recognize_detected_plates(frame, plates, ocr)

                # Associate plate observations with tracked vehicles
                plates = associate_plates_with_vehicles(plates, objects)

                # Update object trajectory history
                update_track_history(objects, current_frame, timestamp)

                # Draw saved camera zones first, then detections on top.
                annotated = draw_zones(frame.copy(), zones)
                annotated = draw_detections(
                    annotated,
                    objects,
                    plates,
                    faces
                )
                writer.write(annotated)

                all_detections = objects + plates + faces

                for item in all_detections:
                    class_counts[item["class_name"]] += 1

                    if item["source_model"] == "license_plate":
                        if item.get("vehicle_track_id") is not None:
                            matched_plates += 1

                total_detections += len(all_detections)

                frame_record = {
                    "camera_id": CAMERA_ID,
                    "zone_config_version": zone_config["config_version"],
                    "frame_index": current_frame,
                    "timestamp_sec": timestamp,
                    "tracked_objects": objects,
                    "license_plates": plates,
                    "faces": faces
                }

                jf.write(json.dumps(frame_record) + "\n")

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
                        "x1": x1,
                        "y1": y1,
                        "x2": x2,
                        "y2": y2,
                        "source_model": item["source_model"],
                        "registration_number": item.get("registration_number", ""),
                        "ocr_confidence": item.get("ocr_confidence", 0.0)
                    })

                processed_frames += 1

                if processed_frames % 100 == 0:
                    elapsed = time.perf_counter() - start_time
                    processing_fps = processed_frames / max(elapsed, 1e-9)

                    print(
                        f"Processed {processed_frames}/{total_frames} "
                        f"| FPS: {processing_fps:.2f} "
                        f"| Tracks: {len(track_registry)}"
                    )

    finally:
        cap.release()
        writer.release()

    elapsed = time.perf_counter() - start_time
    average_fps = processed_frames / max(elapsed, 1e-9)
    track_records = list(track_registry.values())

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
            "processed_frames": processed_frames
        },
        "statistics": {
            "total_frame_detections": total_detections,
            "unique_tracks": len(track_records),
            "class_detection_counts": dict(class_counts),
            "associated_plate_observations": matched_plates,
            "processing_time_seconds": elapsed,
            "average_processing_fps": average_fps
        },
        "tracks": track_records,
        "outputs": {
            "video": str(output_video),
            "jsonl": str(output_jsonl),
            "csv": str(output_csv)
        }
    }

    with output_summary.open("w", encoding="utf-8") as file:
        json.dump(summary, file, indent=4)

    print("\n" + "=" * 55)
    print("OBJECT TRACKING COMPLETED")
    print("=" * 55)
    print("Camera:", CAMERA_ID)
    print("Processed frames:", processed_frames)
    print("Unique tracks:", len(track_records))
    print("Total frame detections:", total_detections)
    print("Associated plate observations:", matched_plates)
    print("Average FPS:", round(average_fps, 2))

    print("\nClass counts:")
    for name, count in sorted(class_counts.items()):
        print(f"{name}: {count}")

    print("\nOutput files:")
    print(output_video)
    print(output_jsonl)
    print(output_csv)
    print(output_summary)
