"""Stable zone-selection class catalog, independent of GPU/model imports.

The global IDs match border-ai-engine/class_catalog.py:
0..79 COCO, 80 license_plate, 81 face.
"""
from __future__ import annotations

from typing import Any

COCO_CLASS_NAMES = [
    "person", "bicycle", "car", "motorcycle", "airplane", "bus",
    "train", "truck", "boat", "traffic light", "fire hydrant",
    "stop sign", "parking meter", "bench", "bird", "cat", "dog",
    "horse", "sheep", "cow", "elephant", "bear", "zebra", "giraffe",
    "backpack", "umbrella", "handbag", "tie", "suitcase", "frisbee",
    "skis", "snowboard", "sports ball", "kite", "baseball bat",
    "baseball glove", "skateboard", "surfboard", "tennis racket",
    "bottle", "wine glass", "cup", "fork", "knife", "spoon", "bowl",
    "banana", "apple", "sandwich", "orange", "broccoli", "carrot",
    "hot dog", "pizza", "donut", "cake", "chair", "couch",
    "potted plant", "bed", "dining table", "toilet", "tv", "laptop",
    "mouse", "remote", "keyboard", "cell phone", "microwave", "oven",
    "toaster", "sink", "refrigerator", "book", "clock", "vase",
    "scissors", "teddy bear", "hair drier", "toothbrush",
]


def get_class_catalog() -> list[dict[str, Any]]:
    if len(COCO_CLASS_NAMES) != 80:
        raise RuntimeError("The zone class catalog must contain exactly 80 COCO classes.")
    items: list[dict[str, Any]] = []
    for class_id, name in enumerate(COCO_CLASS_NAMES):
        items.append({
            "selection_key": f"coco:{class_id}",
            "global_class_id": class_id,
            "model_class_id": class_id,
            "source_model": "coco",
            "class_name": name,
            "display_label": f"{name} — COCO #{class_id}",
            "group": "coco",
        })
    items.extend([
        {
            "selection_key": "license_plate:0", "global_class_id": 80,
            "model_class_id": 0, "source_model": "license_plate",
            "class_name": "license_plate", "display_label": "license_plate — License Plate Detector",
            "group": "specialized",
        },
        {
            "selection_key": "face_detection:0", "global_class_id": 81,
            "model_class_id": 0, "source_model": "face_detection",
            "class_name": "face", "display_label": "face — Face Detector",
            "group": "specialized",
        },
    ])
    return items
