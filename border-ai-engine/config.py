from pathlib import Path
import torch

# This file is in <repository-root>/border-ai-engine/.
# parents[1] therefore resolves to the repository root.
PROJECT_ROOT = Path(__file__).resolve().parents[1]

COCO_MODEL_PATH = PROJECT_ROOT / "models" / "general_detector" / "yolo26n.pt"
PLATE_MODEL_PATH = PROJECT_ROOT / "models" / "license_plate_detector" / "plate_best.pt"
FACE_MODEL_PATH = PROJECT_ROOT / "models" / "face_detector" / "best_face_detection.pt"

VIDEO_PATH = PROJECT_ROOT / "test_videos" / "border.mp4"
OUTPUT_DIR = PROJECT_ROOT / "runs" / "multi_model_tracking"

# Camera/zone configuration is shared by the camera editor and video pipeline.
CAMERA_CONFIG_DIR = PROJECT_ROOT / "camera_configs"
CAMERA_ID = "CAM_001"  # Change this when processing footage from another camera.

OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
CAMERA_CONFIG_DIR.mkdir(parents=True, exist_ok=True)

IMAGE_SIZE = 640
COCO_CONF = 0.10
PLATE_CONF = 0.25
FACE_IMAGE_SIZE = 640
FACE_CONF = 0.25
FACE_IOU_THRESHOLD = 0.45
IOU_THRESHOLD = 0.70
DEVICE = 0 if torch.cuda.is_available() else "cpu"
TRACKER = "bytetrack.yaml"

# None means do not filter COCO classes: all 80 classes are passed through
# YOLO26 tracking and remain available to camera-zone class selection.
TRACK_CLASS_IDS = None
VEHICLE_CLASSES = {"car", "motorcycle", "bus", "truck"}
PLATE_GLOBAL_CLASS_ID = 80
TRAJECTORY_LENGTH = 30
VIDEO_STRIDE = 1

COLORS = {
    "coco": (255, 140, 0),
    "license_plate": (0, 200, 0),
    "face": (255, 0, 255)
}
