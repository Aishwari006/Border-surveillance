
# ---------------------------------------------------------
# 1. CONFIGURE TENSORFLOW TO USE CPU ONLY
# ---------------------------------------------------------

import tensorflow as tf

# Hide GPU devices from TensorFlow.
# This does NOT disable GPU access for PyTorch.
tf.config.set_visible_devices([], "GPU")

print("=" * 60)
print("TENSORFLOW DEVICE CONFIGURATION")
print("=" * 60)
print("TensorFlow version:", tf.__version__)
print("TensorFlow visible GPUs:", tf.config.get_visible_devices("GPU"))
print("TensorFlow will run on CPU.")
print("=" * 60)


# ---------------------------------------------------------
# 2. IMPORT PROJECT MODULES AFTER TENSORFLOW CONFIGURATION
# ---------------------------------------------------------

from config import PROJECT_ROOT
from model_loader import load_models
from plate_ocr import PlateOCR
from video_pipeline import process_video


# ---------------------------------------------------------
# 3. MAIN APPLICATION
# ---------------------------------------------------------

if __name__ == "__main__":

    print("=" * 60)
    print("BORDER SURVEILLANCE - OBJECT TRACKING")
    print("=" * 60)

    print("Project root:", PROJECT_ROOT)

    # Load all models
    coco_model, plate_model, face_model, anomaly_pipeline = load_models()

    # Initialize PaddleOCR once before processing the video
    ocr = PlateOCR()

    # Process video
    process_video(
        coco_model,
        plate_model,
        face_model,
        ocr,
        anomaly_pipeline
    )
