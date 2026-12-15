
from __future__ import annotations

import csv
import json
import time
from collections import Counter
from pathlib import Path

import cv2
import torch
from ultralytics import YOLO


# ============================================================
# 1. PROJECT PATHS
# ============================================================

PROJECT_ROOT = Path(__file__).resolve().parents[1]

COCO_MODEL_PATH = (
    PROJECT_ROOT / "models" / "general_detector" / "yolo26n.pt"
)

PLATE_MODEL_PATH = (
    PROJECT_ROOT / "models" / "license_plate_detector" / "plate_best.pt"
)

VIDEO_PATH = (
    PROJECT_ROOT / "test_videos" / "road_cars_people.mp4"
)

OUTPUT_DIR = (
    PROJECT_ROOT / "runs" / "multi_model_detection"
)

OUTPUT_DIR.mkdir(parents=True, exist_ok=True)


# ============================================================
# 2. INFERENCE CONFIGURATION
# ============================================================

IMAGE_SIZE = 640

COCO_CONF = 0.25
PLATE_CONF = 0.25

IOU_THRESHOLD = 0.70

DEVICE = 0 if torch.cuda.is_available() else "cpu"

# Process every frame.
VIDEO_STRIDE = 1

# Global class ID for the additional license plate class.
PLATE_GLOBAL_CLASS_ID = 80


# ============================================================
# 3. LOAD MODELS
# ============================================================

def load_models():

    print("\nLoading YOLO models...")

    if not COCO_MODEL_PATH.is_file():
        raise FileNotFoundError(
            f"COCO model not found: {COCO_MODEL_PATH}"
        )

    if not PLATE_MODEL_PATH.is_file():
        raise FileNotFoundError(
            f"License plate model not found: {PLATE_MODEL_PATH}"
        )

    print("Loading COCO detector...")
    coco_model = YOLO(str(COCO_MODEL_PATH))

    print("Loading license plate detector...")
    plate_model = YOLO(str(PLATE_MODEL_PATH))

    if len(coco_model.names) != 80:
        raise ValueError(
            f"Expected 80 COCO classes, found {len(coco_model.names)}"
        )

    if len(plate_model.names) != 1:
        raise ValueError(
            f"Expected 1 plate class, found {len(plate_model.names)}"
        )

    print("\nCOCO classes:", len(coco_model.names))
    print("Plate classes:", plate_model.names)
    print("Device:", DEVICE)

    if torch.cuda.is_available():
        print("GPU:", torch.cuda.get_device_name(0))

    print("\nBoth models loaded successfully!")

    return coco_model, plate_model


# ============================================================
# 4. EXTRACT DETECTIONS
# ============================================================

def extract_detections(
    result,
    source_model: str,
    global_class_id: int | None = None
):

    detections = []

    if result.boxes is None or len(result.boxes) == 0:
        return detections

    boxes = result.boxes

    coordinates = boxes.xyxy.cpu().numpy()
    confidences = boxes.conf.cpu().numpy()
    class_ids = boxes.cls.cpu().numpy().astype(int)

    for bbox, confidence, local_id in zip(
        coordinates, confidences, class_ids
    ):

        if source_model == "license_plate":

            class_id = PLATE_GLOBAL_CLASS_ID
            class_name = "license_plate"

        else:

            class_id = int(local_id)
            class_name = result.names[class_id]

        x1, y1, x2, y2 = map(float, bbox)

        detections.append({
            "global_class_id": class_id,
            "local_class_id": int(local_id),
            "class_name": str(class_name),
            "confidence": float(confidence),
            "bbox_xyxy": [x1, y1, x2, y2],
            "source_model": source_model
        })

    return detections


# ============================================================
# 5. DRAW DETECTIONS
# ============================================================

def draw_detections(frame, detections):

    colors = {
        "coco": (255, 140, 0),          # Orange
        "license_plate": (0, 200, 0)   # Green
    }

    for detection in detections:

        x1, y1, x2, y2 = map(
            int, detection["bbox_xyxy"]
        )

        color = colors[detection["source_model"]]

        label = (
            f'{detection["class_name"]} '
            f'{detection["confidence"]:.2f}'
        )

        cv2.rectangle(
            frame,
            (x1, y1),
            (x2, y2),
            color,
            2
        )

        (text_w, text_h), baseline = cv2.getTextSize(
            label,
            cv2.FONT_HERSHEY_SIMPLEX,
            0.5,
            1
        )

        label_y = max(y1, text_h + 8)

        cv2.rectangle(
            frame,
            (x1, label_y - text_h - 8),
            (x1 + text_w + 8, label_y + baseline),
            color,
            -1
        )

        cv2.putText(
            frame,
            label,
            (x1 + 4, label_y - 4),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.5,
            (255, 255, 255),
            1,
            cv2.LINE_AA
        )

    return frame


# ============================================================
# 6. VIDEO PROCESSING
# ============================================================

def process_video(coco_model, plate_model):

    if not VIDEO_PATH.is_file():
        raise FileNotFoundError(
            f"Input video not found: {VIDEO_PATH}"
        )

    print("\nOpening video:", VIDEO_PATH)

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

    duration = total_frames / fps

    print(f"Resolution: {width}x{height}")
    print(f"FPS: {fps:.2f}")
    print(f"Total frames: {total_frames}")
    print(f"Duration: {duration:.2f}s")

    # --------------------------------------------------------
    # OUTPUT FILES
    # --------------------------------------------------------

    output_video = (
        OUTPUT_DIR / f"{VIDEO_PATH.stem}_combined.mp4"
    )

    output_jsonl = (
        OUTPUT_DIR / f"{VIDEO_PATH.stem}_detections.jsonl"
    )

    output_csv = (
        OUTPUT_DIR / f"{VIDEO_PATH.stem}_detections.csv"
    )

    output_summary = (
        OUTPUT_DIR / f"{VIDEO_PATH.stem}_summary.json"
    )

    fourcc = cv2.VideoWriter_fourcc(*"mp4v")

    writer = cv2.VideoWriter(
        str(output_video),
        fourcc,
        fps / VIDEO_STRIDE,
        (width, height)
    )

    if not writer.isOpened():
        cap.release()
        raise RuntimeError("Unable to initialize video writer.")

    # --------------------------------------------------------
    # STATISTICS
    # --------------------------------------------------------

    frame_index = 0
    processed_frames = 0
    total_detections = 0

    class_counts = Counter()
    start_time = time.perf_counter()

    csv_fields = [
        "frame_index",
        "timestamp_sec",
        "global_class_id",
        "local_class_id",
        "class_name",
        "confidence",
        "x1", "y1", "x2", "y2",
        "source_model"
    ]

    try:

        with (
            output_jsonl.open("w", encoding="utf-8") as json_file,
            output_csv.open("w", newline="", encoding="utf-8") as csv_file
        ):

            csv_writer = csv.DictWriter(
                csv_file,
                fieldnames=csv_fields
            )

            csv_writer.writeheader()

            # ====================================================
            # FRAME LOOP
            # ====================================================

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
                # MODEL 1: COCO DETECTION
                # ------------------------------------------------

                coco_results = coco_model.predict(
                    source=frame,
                    imgsz=IMAGE_SIZE,
                    conf=COCO_CONF,
                    iou=IOU_THRESHOLD,
                    device=DEVICE,
                    verbose=False
                )

                coco_detections = extract_detections(
                    coco_results[0],
                    source_model="coco"
                )

                # ------------------------------------------------
                # MODEL 2: LICENSE PLATE DETECTION
                # ------------------------------------------------

                plate_results = plate_model.predict(
                    source=frame,
                    imgsz=IMAGE_SIZE,
                    conf=PLATE_CONF,
                    iou=IOU_THRESHOLD,
                    device=DEVICE,
                    verbose=False
                )

                plate_detections = extract_detections(
                    plate_results[0],
                    source_model="license_plate"
                )

                # ------------------------------------------------
                # COMBINE BOTH MODELS
                # ------------------------------------------------

                all_detections = (
                    coco_detections + plate_detections
                )

                # No cross-model NMS:
                # Car and its license plate are separate objects.

                for det in all_detections:
                    class_counts[det["class_name"]] += 1

                total_detections += len(all_detections)

                # ------------------------------------------------
                # ANNOTATE FRAME
                # ------------------------------------------------

                annotated_frame = draw_detections(
                    frame.copy(),
                    all_detections
                )

                writer.write(annotated_frame)

                # ------------------------------------------------
                # JSONL: ONE RECORD PER FRAME
                # ------------------------------------------------

                frame_record = {
                    "frame_index": current_frame,
                    "timestamp_sec": timestamp,
                    "detections": all_detections
                }

                json_file.write(
                    json.dumps(frame_record) + "\n"
                )

                # ------------------------------------------------
                # CSV: ONE ROW PER DETECTION
                # ------------------------------------------------

                for det in all_detections:

                    x1, y1, x2, y2 = det["bbox_xyxy"]

                    csv_writer.writerow({
                        "frame_index": current_frame,
                        "timestamp_sec": timestamp,
                        "global_class_id": det["global_class_id"],
                        "local_class_id": det["local_class_id"],
                        "class_name": det["class_name"],
                        "confidence": det["confidence"],
                        "x1": x1,
                        "y1": y1,
                        "x2": x2,
                        "y2": y2,
                        "source_model": det["source_model"]
                    })

                processed_frames += 1

                if processed_frames % 100 == 0:

                    elapsed = time.perf_counter() - start_time

                    processing_fps = (
                        processed_frames / max(elapsed, 1e-9)
                    )

                    print(
                        f"Frames: {processed_frames}/{total_frames} "
                        f"| FPS: {processing_fps:.2f} "
                        f"| Detections: {total_detections}"
                    )

    finally:

        cap.release()
        writer.release()

    # ============================================================
    # 7. SAVE SUMMARY
    # ============================================================

    elapsed = time.perf_counter() - start_time

    average_fps = processed_frames / max(elapsed, 1e-9)

    summary = {
        "input_video": str(VIDEO_PATH),
        "models": {
            "coco": str(COCO_MODEL_PATH),
            "license_plate": str(PLATE_MODEL_PATH)
        },
        "device": str(DEVICE),
        "video": {
            "width": width,
            "height": height,
            "fps": fps,
            "total_frames": total_frames,
            "processed_frames": processed_frames,
            "duration_seconds": duration
        },
        "statistics": {
            "processing_time_seconds": elapsed,
            "average_processing_fps": average_fps,
            "total_frame_detections": total_detections,
            "class_detection_counts": dict(class_counts)
        },
        "outputs": {
            "annotated_video": str(output_video),
            "jsonl": str(output_jsonl),
            "csv": str(output_csv)
        }
    }

    with output_summary.open("w", encoding="utf-8") as f:
        json.dump(summary, f, indent=4)

    print("\n" + "=" * 55)
    print("MULTI-MODEL DETECTION COMPLETED")
    print("=" * 55)

    print("Processed frames:", processed_frames)
    print("Total detections:", total_detections)
    print("Processing FPS:", round(average_fps, 2))

    print("\nClass counts:")

    for name, count in sorted(class_counts.items()):
        print(f"{name}: {count}")

    print("\nGenerated files:")
    print("Video:", output_video)
    print("JSONL:", output_jsonl)
    print("CSV:", output_csv)
    print("Summary:", output_summary)


# ============================================================
# 8. MAIN
# ============================================================

if __name__ == "__main__":

    print("=" * 60)
    print("BORDER SURVEILLANCE - MULTI-MODEL DETECTION")
    print("=" * 60)

    print("Project root:", PROJECT_ROOT)

    coco_model, plate_model = load_models()

    process_video(coco_model, plate_model)
