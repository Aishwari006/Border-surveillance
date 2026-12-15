from config import PLATE_GLOBAL_CLASS_ID
from plate_ocr import PlateOCR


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
        coordinates, confidences, class_ids, track_ids
    ):
        x1, y1, x2, y2 = map(float, bbox)
        class_name = result.names[int(class_id)]

        footpoint = [
            (x1 + x2) / 2,
            y2
        ]

        objects.append({
            "global_class_id": int(class_id),
            "class_name": class_name,
            "confidence": float(confidence),
            "bbox_xyxy": [x1, y1, x2, y2],
            "track_id": int(track_id) if track_id is not None else None,
            "footpoint": footpoint,
            "source_model": "coco"
        })

    return objects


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


def recognize_detected_plates(frame, plates, ocr):
    height, width = frame.shape[:2]

    for plate in plates:
        x1, y1, x2, y2 = map(int, plate["bbox_xyxy"])

        # Clip coordinates to the frame boundaries.
        x1 = max(0, min(x1, width))
        x2 = max(0, min(x2, width))
        y1 = max(0, min(y1, height))
        y2 = max(0, min(y2, height))

        plate_crop = frame[y1:y2, x1:x2]

        recognized_text, ocr_confidence = ocr.recognize_plate(plate_crop)

        plate["registration_number"] = recognized_text
        plate["ocr_confidence"] = ocr_confidence

    return plates
