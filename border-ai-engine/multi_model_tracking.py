
"""
Border Surveillance Intelligence Platform
Multi-Model Detection + ByteTrack Object Tracking

Models:
1. YOLO26 COCO - 80 classes
2. Custom YOLO26 License Plate - 1 class

Tracking:
- ByteTrack for people and vehicles.
- Persistent IDs across consecutive video frames.
- Vehicle-license-plate association using bounding-box geometry.
- Track trajectory visualization.

Outputs:
- Annotated MP4
- Frame-level JSONL
- Detection CSV
- Track summary JSON
"""

from __future__ import annotations

import csv
import json
import time

from collections import Counter, defaultdict, deque
from pathlib import Path

import cv2
import torch
from ultralytics import YOLO

from plate_ocr import PlateOCR


# ============================================================
# 1. PROJECT CONFIGURATION
# ============================================================

PROJECT_ROOT = Path(__file__).resolve().parents[1]

COCO_MODEL_PATH = (
    PROJECT_ROOT / "models" / "general_detector" / "yolo26n.pt"
)

PLATE_MODEL_PATH = (
    PROJECT_ROOT / "models" / "license_plate_detector" / "plate_best.pt"
)

VIDEO_PATH = (
    PROJECT_ROOT / "test_videos" / "nighttime.mp4"
)

OUTPUT_DIR = (
    PROJECT_ROOT / "runs" / "multi_model_tracking"
)

OUTPUT_DIR.mkdir(parents=True, exist_ok=True)


# ============================================================
# 2. MODEL CONFIGURATION
# ============================================================

IMAGE_SIZE = 640

# ByteTrack's default low-confidence threshold is 0.1.
# Keep detector confidence low enough for its second-stage
# association to use low-confidence detections.
COCO_CONF = 0.10

PLATE_CONF = 0.25

IOU_THRESHOLD = 0.70

DEVICE = 0 if torch.cuda.is_available() else "cpu"

TRACKER = "bytetrack.yaml"

# COCO classes:
# 0 = person
# 1 = bicycle
# 2 = car
# 3 = motorcycle
# 5 = bus
# 7 = truck

TRACK_CLASS_IDS = [0, 1, 2, 3, 5, 7]

VEHICLE_CLASSES = {
    "car",
    "motorcycle",
    "bus",
    "truck"
}

PLATE_GLOBAL_CLASS_ID = 80

# Number of recent positions retained for drawing trajectories.
TRAJECTORY_LENGTH = 30

# Process every frame. Keep at 1 for reliable sequential tracking.
VIDEO_STRIDE = 1


# ============================================================
# 3. LOAD MODELS
# ============================================================

def load_models():

    print("\nLoading models...")

    if not COCO_MODEL_PATH.is_file():
        raise FileNotFoundError(
            f"COCO weights not found: {COCO_MODEL_PATH}"
        )

    if not PLATE_MODEL_PATH.is_file():
        raise FileNotFoundError(
            f"Plate weights not found: {PLATE_MODEL_PATH}"
        )

    coco_model = YOLO(str(COCO_MODEL_PATH))
    plate_model = YOLO(str(PLATE_MODEL_PATH))

    if len(coco_model.names) != 80:
        raise ValueError("COCO model must have 80 classes.")

    if len(plate_model.names) != 1:
        raise ValueError("Plate model must have one class.")

    print("COCO model loaded:", len(coco_model.names), "classes")
    print("Plate model loaded:", plate_model.names)
    print("Device:", DEVICE)

    return coco_model, plate_model


# ============================================================
# 4. EXTRACT TRACKED COCO DETECTIONS
# ============================================================

def extract_tracked_objects(result):

    objects = []

    if result.boxes is None or len(result.boxes) == 0:
        return objects

    boxes = result.boxes

    coordinates = boxes.xyxy.cpu().numpy()
    confidences = boxes.conf.cpu().numpy()
    class_ids = boxes.cls.cpu().numpy().astype(int)

    if boxes.id is not None:
        track_ids = boxes.id.int().cpu().numpy()
    else:
        track_ids = [None] * len(boxes)

    for bbox, confidence, class_id, track_id in zip(
        coordinates,
        confidences,
        class_ids,
        track_ids
    ):

        x1, y1, x2, y2 = map(float, bbox)

        class_name = result.names[int(class_id)]

        # Bottom-center point is useful as an approximate
        # ground-contact point for future zone monitoring.
        footpoint = [
            (x1 + x2) / 2,
            y2
        ]

        objects.append({
            "global_class_id": int(class_id),
            "class_name": class_name,
            "confidence": float(confidence),
            "bbox_xyxy": [x1, y1, x2, y2],
            "track_id": (
                int(track_id)
                if track_id is not None
                else None
            ),
            "footpoint": footpoint,
            "source_model": "coco"
        })

    return objects


# ============================================================
# 5. EXTRACT LICENSE PLATE DETECTIONS
# ============================================================

def extract_plate_detections(result):

    plates = []

    if result.boxes is None or len(result.boxes) == 0:
        return plates

    boxes = result.boxes

    coordinates = boxes.xyxy.cpu().numpy()
    confidences = boxes.conf.cpu().numpy()

    for bbox, confidence in zip(coordinates, confidences):

        x1, y1, x2, y2 = map(float, bbox)

        plates.append({
            "global_class_id": PLATE_GLOBAL_CLASS_ID,
            "class_name": "license_plate",
            "confidence": float(confidence),
            "bbox_xyxy": [x1, y1, x2, y2],
            "vehicle_track_id": None,
            "associated_vehicle_class": None,
            "association_method": None,
            "source_model": "license_plate"
        })

    return plates


# ============================================================
# 5A. RECOGNIZE DETECTED LICENSE PLATES USING PADDLEOCR
# ============================================================

def recognize_detected_plates(frame, plates, ocr):

    height, width = frame.shape[:2]

    for plate in plates:

        x1, y1, x2, y2 = map(
            int, plate["bbox_xyxy"]
        )

        # Clip coordinates to the frame boundaries.
        x1 = max(0, min(x1, width))
        x2 = max(0, min(x2, width))
        y1 = max(0, min(y1, height))
        y2 = max(0, min(y2, height))

        # Crop the detected license plate from the original frame.
        plate_crop = frame[y1:y2, x1:x2]

        # Recognize the characters using PaddleOCR.
        recognized_text, ocr_confidence = ocr.recognize_plate(
            plate_crop
        )

        plate["registration_number"] = recognized_text
        plate["ocr_confidence"] = ocr_confidence

    return plates


# ============================================================
# 6. ASSOCIATE PLATES WITH VEHICLE TRACKS
# ============================================================

def associate_plates_with_vehicles(plates, objects):

    """
    Associate a plate with a tracked vehicle when the center
    of the plate bounding box lies inside the vehicle box.

    If multiple vehicles contain the center, select the
    smallest containing vehicle bounding box.
    """

    tracked_vehicles = [
        obj for obj in objects
        if (
            obj["class_name"] in VEHICLE_CLASSES
            and obj["track_id"] is not None
        )
    ]

    for plate in plates:

        px1, py1, px2, py2 = plate["bbox_xyxy"]

        plate_center_x = (px1 + px2) / 2
        plate_center_y = (py1 + py2) / 2

        candidates = []

        for vehicle in tracked_vehicles:

            vx1, vy1, vx2, vy2 = vehicle["bbox_xyxy"]

            is_inside = (
                vx1 <= plate_center_x <= vx2
                and vy1 <= plate_center_y <= vy2
            )

            if is_inside:

                area = (vx2 - vx1) * (vy2 - vy1)

                candidates.append((area, vehicle))

        if candidates:

            # Select the smallest enclosing vehicle box.
            _, matched_vehicle = min(
                candidates,
                key=lambda item: item[0]
            )

            plate["vehicle_track_id"] = (
                matched_vehicle["track_id"]
            )

            plate["associated_vehicle_class"] = (
                matched_vehicle["class_name"]
            )

            plate["association_method"] = (
                "plate_center_inside_vehicle_bbox"
            )

    return plates


# ============================================================
# 7. TRACK HISTORY
# ============================================================

track_history = defaultdict(
    lambda: deque(maxlen=TRAJECTORY_LENGTH)
)

track_registry = {}


def update_track_history(objects, frame_index, timestamp):

    for obj in objects:

        track_id = obj["track_id"]

        if track_id is None:
            continue

        key = (obj["class_name"], track_id)

        x, y = obj["footpoint"]

        track_history[key].append(
            (int(x), int(y))
        )

        if key not in track_registry:

            track_registry[key] = {
                "track_id": track_id,
                "class_name": obj["class_name"],
                "first_frame": frame_index,
                "last_frame": frame_index,
                "first_timestamp": timestamp,
                "last_timestamp": timestamp,
                "observations": 0
            }

        record = track_registry[key]

        record["last_frame"] = frame_index
        record["last_timestamp"] = timestamp
        record["observations"] += 1


# ============================================================
# 8. DRAW TRACKS AND DETECTIONS
# ============================================================

COLORS = {
    "coco": (255, 140, 0),
    "license_plate": (0, 200, 0)
}


def draw_label(frame, label, x, y, color):

    font = cv2.FONT_HERSHEY_SIMPLEX
    scale = 0.5
    thickness = 1

    (text_w, text_h), baseline = cv2.getTextSize(
        label, font, scale, thickness
    )

    y = max(y, text_h + 8)

    cv2.rectangle(
        frame,
        (x, y - text_h - 8),
        (x + text_w + 8, y + baseline),
        color,
        -1
    )

    cv2.putText(
        frame,
        label,
        (x + 4, y - 4),
        font,
        scale,
        (255, 255, 255),
        thickness,
        cv2.LINE_AA
    )


def draw_detections(frame, objects, plates):

    # Draw tracked people and vehicles.
    for obj in objects:

        x1, y1, x2, y2 = map(
            int, obj["bbox_xyxy"]
        )

        track_id = obj["track_id"]

        if track_id is not None:

            label = (
                f'{obj["class_name"]} '
                f'ID:{track_id} '
                f'{obj["confidence"]:.2f}'
            )

        else:

            label = (
                f'{obj["class_name"]} '
                f'{obj["confidence"]:.2f}'
            )

        color = COLORS["coco"]

        cv2.rectangle(
            frame,
            (x1, y1),
            (x2, y2),
            color,
            2
        )

        draw_label(frame, label, x1, y1, color)

        # Draw trajectory for tracks with an assigned ID.
        if track_id is not None:

            key = (obj["class_name"], track_id)

            points = list(track_history[key])

            if len(points) >= 2:

                import numpy as np

                points_array = np.array(
                    points,
                    dtype=np.int32
                ).reshape((-1, 1, 2))

                cv2.polylines(
                    frame,
                    [points_array],
                    False,
                    color,
                    2
                )

    # Draw license plate detections.
    for plate in plates:

        x1, y1, x2, y2 = map(
            int, plate["bbox_xyxy"]
        )

        vehicle_id = plate["vehicle_track_id"]

        label = (
            f'{plate.get("registration_number", "Unknown")} '
            f'| YOLO: {plate["confidence"]:.2f} '
            f'| OCR: {plate.get("ocr_confidence", 0.0):.2f}'
        )

        if vehicle_id is not None:
            label += f' | Vehicle ID:{vehicle_id}'

        color = COLORS["license_plate"]

        cv2.rectangle(
            frame,
            (x1, y1),
            (x2, y2),
            color,
            2
        )

        draw_label(frame, label, x1, y1, color)

    return frame


# ============================================================
# 9. MAIN VIDEO TRACKING PIPELINE
# ============================================================

def process_video(coco_model, plate_model, ocr):

    if not VIDEO_PATH.is_file():
        raise FileNotFoundError(
            f"Video not found: {VIDEO_PATH}"
        )

    cap = cv2.VideoCapture(str(VIDEO_PATH))

    if not cap.isOpened():
        raise RuntimeError("Unable to open video.")

    fps = cap.get(cv2.CAP_PROP_FPS)

    width = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH))
    height = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))

    total_frames = int(
        cap.get(cv2.CAP_PROP_FRAME_COUNT)
    )

    if fps <= 0 or width <= 0 or height <= 0:
        cap.release()
        raise RuntimeError("Invalid video metadata.")

    output_video = (
        OUTPUT_DIR / f"{VIDEO_PATH.stem}_tracked.mp4"
    )

    output_jsonl = (
        OUTPUT_DIR / f"{VIDEO_PATH.stem}_tracking.jsonl"
    )

    output_csv = (
        OUTPUT_DIR / f"{VIDEO_PATH.stem}_tracking.csv"
    )

    output_summary = (
        OUTPUT_DIR / f"{VIDEO_PATH.stem}_tracks_summary.json"
    )

    writer = cv2.VideoWriter(
        str(output_video),
        cv2.VideoWriter_fourcc(*"mp4v"),
        fps / VIDEO_STRIDE,
        (width, height)
    )

    if not writer.isOpened():
        cap.release()
        raise RuntimeError("Unable to create output video.")

    # Reset tracker-related state for this video.
    track_history.clear()
    track_registry.clear()

    class_counts = Counter()
    total_detections = 0
    matched_plates = 0

    frame_index = 0
    processed_frames = 0

    start_time = time.perf_counter()

    csv_fields = [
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

            csv_writer = csv.DictWriter(
                cf,
                fieldnames=csv_fields
            )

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

                # ------------------------------------------------
                # COCO MODEL + BYTETRACK
                # ------------------------------------------------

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

                objects = extract_tracked_objects(
                    coco_result
                )

                # ------------------------------------------------
                # LICENSE PLATE MODEL
                # ------------------------------------------------

                plate_result = plate_model.predict(
                    source=frame,
                    conf=PLATE_CONF,
                    iou=IOU_THRESHOLD,
                    imgsz=IMAGE_SIZE,
                    device=DEVICE,
                    verbose=False
                )[0]

                plates = extract_plate_detections(
                    plate_result
                )

                # ------------------------------------------------
                # PADDLEOCR LICENSE PLATE RECOGNITION
                # ------------------------------------------------

                plates = recognize_detected_plates(
                    frame,
                    plates,
                    ocr
                )

                # ------------------------------------------------
                # VEHICLE-PLATE ASSOCIATION
                # ------------------------------------------------

                plates = associate_plates_with_vehicles(
                    plates,
                    objects
                )

                # ------------------------------------------------
                # TRACK HISTORY
                # ------------------------------------------------

                update_track_history(
                    objects,
                    current_frame,
                    timestamp
                )

                # ------------------------------------------------
                # DRAW OUTPUT
                # ------------------------------------------------

                annotated = draw_detections(
                    frame.copy(),
                    objects,
                    plates
                )

                writer.write(annotated)

                # ------------------------------------------------
                # STATISTICS
                # ------------------------------------------------

                all_detections = objects + plates

                for item in all_detections:

                    class_counts[item["class_name"]] += 1

                    if item["source_model"] == "license_plate":
                        if item["vehicle_track_id"] is not None:
                            matched_plates += 1

                total_detections += len(all_detections)

                # ------------------------------------------------
                # JSONL OUTPUT
                # ------------------------------------------------

                frame_record = {
                    "frame_index": current_frame,
                    "timestamp_sec": timestamp,
                    "tracked_objects": objects,
                    "license_plates": plates
                }

                jf.write(
                    json.dumps(frame_record) + "\n"
                )

                # ------------------------------------------------
                # CSV OUTPUT
                # ------------------------------------------------

                for item in all_detections:

                    x1, y1, x2, y2 = item["bbox_xyxy"]

                    csv_writer.writerow({
                        "frame_index": current_frame,
                        "timestamp_sec": timestamp,
                        "class_name": item["class_name"],
                        "global_class_id": item["global_class_id"],
                        "confidence": item["confidence"],
                        "track_id": item.get("track_id"),
                        "vehicle_track_id": item.get(
                            "vehicle_track_id"
                        ),
                        "x1": x1,
                        "y1": y1,
                        "x2": x2,
                        "y2": y2,
                        "source_model": item["source_model"],
                        "registration_number": item.get(
                            "registration_number", ""
                        ),
                        "ocr_confidence": item.get(
                            "ocr_confidence", 0.0
                        )
                    })

                processed_frames += 1

                if processed_frames % 100 == 0:

                    elapsed = (
                        time.perf_counter() - start_time
                    )

                    processing_fps = (
                        processed_frames / max(elapsed, 1e-9)
                    )

                    print(
                        f"Processed {processed_frames}/{total_frames} "
                        f"| FPS: {processing_fps:.2f} "
                        f"| Tracks: {len(track_registry)}"
                    )

    finally:

        cap.release()
        writer.release()

    # ========================================================
    # 10. SAVE TRACK SUMMARY
    # ========================================================

    elapsed = time.perf_counter() - start_time

    average_fps = (
        processed_frames / max(elapsed, 1e-9)
    )

    track_records = list(track_registry.values())

    summary = {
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

    with output_summary.open("w", encoding="utf-8") as f:
        json.dump(summary, f, indent=4)

    print("\n" + "=" * 55)
    print("OBJECT TRACKING COMPLETED")
    print("=" * 55)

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


# ============================================================
# 10. EXECUTION
# ============================================================

if __name__ == "__main__":

    print("=" * 60)
    print("BORDER SURVEILLANCE - OBJECT TRACKING")
    print("=" * 60)

    print("Project root:", PROJECT_ROOT)

    coco_model, plate_model = load_models()

    # Initialize PaddleOCR once before processing the video.
    ocr = PlateOCR()

    process_video(coco_model, plate_model, ocr)