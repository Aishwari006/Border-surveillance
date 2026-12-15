import cv2
import numpy as np

from config import COLORS
from tracking import track_history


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


def draw_detections(frame, objects, plates, faces):
    # Draw tracked people and vehicles.
    for obj in objects:
        x1, y1, x2, y2 = map(int, obj["bbox_xyxy"])
        track_id = obj["track_id"]

        if track_id is not None:
            label = (
                f'{obj["class_name"]} '
                f'ID:{track_id} '
                f'{obj["confidence"]:.2f}'
            )
        else:
            label = f'{obj["class_name"]} {obj["confidence"]:.2f}'

        color = COLORS["coco"]

        cv2.rectangle(frame, (x1, y1), (x2, y2), color, 2)
        draw_label(frame, label, x1, y1, color)

        if track_id is not None:
            key = (obj["class_name"], track_id)
            points = list(track_history[key])

            if len(points) >= 2:
                points_array = np.array(
                    points, dtype=np.int32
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
        x1, y1, x2, y2 = map(int, plate["bbox_xyxy"])
        vehicle_id = plate["vehicle_track_id"]

        label = (
            f'{plate.get("registration_number", "Unknown")} '
            f'| YOLO: {plate["confidence"]:.2f} '
            f'| OCR: {plate.get("ocr_confidence", 0.0):.2f}'
        )

        if vehicle_id is not None:
            label += f' | Vehicle ID:{vehicle_id}'

        color = COLORS["license_plate"]

        cv2.rectangle(frame, (x1, y1), (x2, y2), color, 2)
        draw_label(frame, label, x1, y1, color)

    # Draw face detections.
    for face in faces:

        x1, y1, x2, y2 = map(
            int, face["bbox_xyxy"]
        )

        label = (
            f'face {face["confidence"]:.2f}'
        )

        color = COLORS["face"]

        cv2.rectangle(
            frame,
            (x1, y1),
            (x2, y2),
            color,
            2
        )

        draw_label(frame, label, x1, y1, color)

    return frame
