from pathlib import Path
import torch

# Keep this file in the SAME directory as the original pipeline script.
# This preserves the original PROJECT_ROOT calculation.
PROJECT_ROOT = Path(__file__).resolve().parents[1]

COCO_MODEL_PATH = PROJECT_ROOT / "models" / "general_detector" / "yolo26n.pt"
PLATE_MODEL_PATH = PROJECT_ROOT / "models" / "license_plate_detector" / "plate_best.pt"
FACE_MODEL_PATH = PROJECT_ROOT / "models" / "face_detector" / "best_face_detection.pt"
VIDEO_PATH = PROJECT_ROOT / "test_videos" / "nighttime.mp4"
OUTPUT_DIR = PROJECT_ROOT / "runs" / "multi_model_tracking"
OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

IMAGE_SIZE = 640
COCO_CONF = 0.10
PLATE_CONF = 0.25
FACE_IMAGE_SIZE = 640
FACE_CONF = 0.25
FACE_IOU_THRESHOLD = 0.45
IOU_THRESHOLD = 0.70
DEVICE = 0 if torch.cuda.is_available() else "cpu"
TRACKER = "bytetrack.yaml"

TRACK_CLASS_IDS = [0, 1, 2, 3, 5, 7]
VEHICLE_CLASSES = {"car", "motorcycle", "bus", "truck"}
PLATE_GLOBAL_CLASS_ID = 80
TRAJECTORY_LENGTH = 30
VIDEO_STRIDE = 1

COLORS = {
    "coco": (255, 140, 0),
    "license_plate": (0, 200, 0),
    "face": (255, 0, 255)
}
