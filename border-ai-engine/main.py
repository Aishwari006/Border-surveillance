from config import PROJECT_ROOT
from model_loader import load_models
from plate_ocr import PlateOCR
from video_pipeline import process_video


if __name__ == "__main__":
    print("=" * 60)
    print("BORDER SURVEILLANCE - OBJECT TRACKING")
    print("=" * 60)
    print("Project root:", PROJECT_ROOT)

    coco_model, plate_model, face_model, anomaly_pipeline = load_models()

    # Initialize PaddleOCR once before processing the video.
    ocr = PlateOCR()

    process_video(
        coco_model,
        plate_model,
        face_model,
        ocr,
        anomaly_pipeline
    )