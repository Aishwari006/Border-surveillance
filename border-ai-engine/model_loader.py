from ultralytics import YOLO

from config import (
    COCO_MODEL_PATH,
    PLATE_MODEL_PATH,
    FACE_MODEL_PATH,
    DEVICE,
)



def load_models():
    print("\nLoading models...")

    if not COCO_MODEL_PATH.is_file():
        raise FileNotFoundError(f"COCO weights not found: {COCO_MODEL_PATH}")

    if not PLATE_MODEL_PATH.is_file():
        raise FileNotFoundError(f"Plate weights not found: {PLATE_MODEL_PATH}")

    if not FACE_MODEL_PATH.is_file():
        raise FileNotFoundError(f"Face weights not found: {FACE_MODEL_PATH}")

    coco_model = YOLO(str(COCO_MODEL_PATH))
    plate_model = YOLO(str(PLATE_MODEL_PATH))
    face_model = YOLO(str(FACE_MODEL_PATH))

    if len(coco_model.names) != 80:
        raise ValueError("COCO model must have 80 classes.")

    if len(plate_model.names) != 1:
        raise ValueError("Plate model must have one class.")

    if len(face_model.names) != 1:
        raise ValueError("Face model must have one class.")

    print("COCO model loaded:", len(coco_model.names), "classes")
    print("Plate model loaded:", plate_model.names)
    print("Face model loaded:", face_model.names)
    print("Device:", DEVICE)

    return coco_model, plate_model, face_model

