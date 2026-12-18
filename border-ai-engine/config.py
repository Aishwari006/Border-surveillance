from pathlib import Path
import torch

# This file is in <repository-root>/border-ai-engine/.
# parents[1] therefore resolves to the repository root.
PROJECT_ROOT = Path(__file__).resolve().parents[1]

COCO_MODEL_PATH = PROJECT_ROOT / "models" / "general_detector" / "yolo26n.pt"
PLATE_MODEL_PATH = PROJECT_ROOT / "models" / "license_plate_detector" / "plate_best.pt"
FACE_MODEL_PATH = PROJECT_ROOT / "models" / "face_detector" / "best_face_detection.pt"
BINARY_MODEL_PATH = PROJECT_ROOT / "models" / "binary_classifier" / "best_model.keras"
ANOMALY_MODEL_PATH = PROJECT_ROOT / "models" / "anomaly_detector" / "model.safetensors"

VIDEO_PATH = PROJECT_ROOT / "test_videos" / "border2.mp4"
OUTPUT_DIR = PROJECT_ROOT / "runs" / "multi_model_tracking"
ANOMALY_OUTPUT_DIR = OUTPUT_DIR / "anomaly_detection"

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

# M5: spatial event detection.
# A small hysteresis margin prevents entry/exit flicker near polygon borders.
ZONE_BOUNDARY_HYSTERESIS_PX = 3.0
# A track missing for longer than this is treated as a new observation.
ZONE_TRACK_MAX_MISSING_SECONDS = 2.0
# Face boxes and unmatched plate boxes do not have stable track IDs yet.
UNTRACKED_ZONE_PRESENCE_COOLDOWN_SECONDS = 5.0

TEMPORAL_STATIONARY_SPEED_THRESHOLD_PX_PER_SEC = 5.0
TEMPORAL_HISTORY_WINDOW_SECONDS = 10.0

LOITERING_THRESHOLD_SECONDS = 60.0
STATIONARY_VEHICLE_THRESHOLD_SECONDS = 30.0

# Zone occupancy analytics. Crowd events are emitted only when the person
# threshold is sustained for the configured duration.
CROWD_MIN_PEOPLE = 5
CROWD_SUSTAIN_SECONDS = 5.0
CROWD_RESET_BELOW_COUNT = 4

# Vehicle presence uses the same image-space motion features as temporal
# analysis; these values are not physical speed units (km/h or m/s).
VEHICLE_PRESENCE_MAX_TRACK_MISSING_SECONDS = 2.0
VEHICLE_PRESENCE_STATIONARY_SPEED_PX_PER_SEC = 5.0
VEHICLE_PRESENCE_STATIONARY_SECONDS = 30.0
