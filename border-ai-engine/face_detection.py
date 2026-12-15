from config import (
    FACE_MODEL_PATH,
    FACE_CONF,
    FACE_IOU_THRESHOLD,
    FACE_IMAGE_SIZE,
    DEVICE
)


def detect_faces(face_model, frame):

    # Run the face detection model on the current frame.
    result = face_model.predict(
        source=frame,
        conf=FACE_CONF,
        iou=FACE_IOU_THRESHOLD,
        imgsz=FACE_IMAGE_SIZE,
        device=DEVICE,
        verbose=False
    )[0]

    faces = []

    if result.boxes is None or len(result.boxes) == 0:
        return faces

    boxes = result.boxes
    coordinates = boxes.xyxy.cpu().numpy()
    confidences = boxes.conf.cpu().numpy()

    for bbox, confidence in zip(coordinates, confidences):

        x1, y1, x2, y2 = map(float, bbox)

        faces.append({
            "global_class_id": 81,
            "class_name": "face",
            "confidence": float(confidence),
            "bbox_xyxy": [x1, y1, x2, y2],
            "source_model": "face_detection"
        })

    return faces
