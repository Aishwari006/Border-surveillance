"""Class catalog shared by the camera zone editor and detection pipeline.

COCO IDs are preserved as 0..79. The two specialist detector classes use
stable project-wide IDs 80 (license_plate) and 81 (face).
"""
from __future__ import annotations

from pathlib import Path
from typing import Any, Iterable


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

COCO_COUNT = 80
PLATE_GLOBAL_CLASS_ID = 80
FACE_GLOBAL_CLASS_ID = 81
TOTAL_CLASS_COUNT = 82


def _normalise_model_names(names: Any, model_label: str) -> list[str]:
    if isinstance(names, dict):
        try:
            keys = sorted(names, key=lambda key: int(key))
        except (TypeError, ValueError) as exc:
            raise ValueError(f"{model_label} class-name keys must be numeric.") from exc
        values = [str(names[key]) for key in keys]
        expected_keys = list(range(len(keys)))
        actual_keys = [int(key) for key in keys]
        if actual_keys != expected_keys:
            raise ValueError(
                f"{model_label} class IDs must be contiguous from 0; got {actual_keys}."
            )
        return values

    if isinstance(names, (list, tuple)):
        return [str(value) for value in names]

    raise TypeError(f"Unsupported class-name structure for {model_label}: {type(names)!r}")


def build_class_catalog(
    coco_names: Iterable[str] = COCO_CLASS_NAMES,
    plate_names: Iterable[str] = ("license_plate",),
    face_names: Iterable[str] = ("face",),
) -> list[dict[str, Any]]:
    """Build the stable 82-class catalog, using model-provided COCO labels."""
    coco = [str(name) for name in coco_names]
    plate = [str(name) for name in plate_names]
    face = [str(name) for name in face_names]

    if len(coco) != COCO_COUNT:
        raise ValueError(f"The general detector must expose 80 COCO classes; got {len(coco)}.")
    if len(plate) != 1:
        raise ValueError(f"The license-plate detector must expose 1 class; got {len(plate)}.")
    if len(face) != 1:
        raise ValueError(f"The face detector must expose 1 class; got {len(face)}.")

    catalog: list[dict[str, Any]] = []
    for class_id, class_name in enumerate(coco):
        catalog.append({
            "selection_key": f"coco:{class_id}",
            "global_class_id": class_id,
            "model_class_id": class_id,
            "source_model": "coco",
            "class_name": class_name,
            "display_label": f"{class_name} — COCO #{class_id}",
        })

    catalog.append({
        "selection_key": "license_plate:0",
        "global_class_id": PLATE_GLOBAL_CLASS_ID,
        "model_class_id": 0,
        "source_model": "license_plate",
        "class_name": "license_plate",
        "model_class_name": plate[0],
        "display_label": "license_plate — License Plate Detector",
    })
    catalog.append({
        "selection_key": "face_detection:0",
        "global_class_id": FACE_GLOBAL_CLASS_ID,
        "model_class_id": 0,
        "source_model": "face_detection",
        "class_name": "face",
        "model_class_name": face[0],
        "display_label": "face — Face Detector",
    })
    return catalog


def get_default_class_catalog() -> list[dict[str, Any]]:
    """Return the standard catalog without loading model weights."""
    return build_class_catalog()


def load_class_catalog_from_weights() -> list[dict[str, Any]]:
    """Read names from the three local checkpoints (no video inference)."""
    from ultralytics import YOLO
    from config import COCO_MODEL_PATH, PLATE_MODEL_PATH, FACE_MODEL_PATH

    model_paths = [
        (COCO_MODEL_PATH, "general COCO"),
        (PLATE_MODEL_PATH, "license-plate"),
        (FACE_MODEL_PATH, "face"),
    ]
    for path, label in model_paths:
        if not Path(path).is_file():
            raise FileNotFoundError(
                f"Cannot build the class list: {label} weights not found at {path}"
            )

    coco_model = YOLO(str(COCO_MODEL_PATH))
    plate_model = YOLO(str(PLATE_MODEL_PATH))
    face_model = YOLO(str(FACE_MODEL_PATH))

    coco_names = _normalise_model_names(coco_model.names, "general COCO model")
    plate_names = _normalise_model_names(plate_model.names, "license-plate model")
    face_names = _normalise_model_names(face_model.names, "face model")

    if len(coco_names) != COCO_COUNT:
        raise ValueError(
            f"Expected 80 classes in YOLO26 COCO weights, found {len(coco_names)}."
        )
    if len(plate_names) != 1:
        raise ValueError(
            f"Expected 1 license-plate class, found {len(plate_names)}."
        )
    if len(face_names) != 1:
        raise ValueError(f"Expected 1 face class, found {len(face_names)}.")

    catalog = build_class_catalog(coco_names, plate_names, face_names)

    # Release references before the editor opens its OpenCV window.
    del coco_model, plate_model, face_model
    return catalog


def print_class_catalog(catalog: list[dict[str, Any]]) -> None:
    print("\nAVAILABLE DETECTION CLASSES (82 TOTAL)")
    print("=" * 72)
    print("YOLO26 COCO — 80 classes")
    for item in catalog:
        if item["source_model"] == "coco":
            print(f"  {item['global_class_id']:>2}  {item['class_name']}")
    print("\nSPECIALIZED DETECTORS — 2 classes")
    for item in catalog:
        if item["source_model"] != "coco":
            print(
                f"  {item['global_class_id']:>2}  {item['class_name']} "
                f"[{item['source_model']}]"
            )
    print("=" * 72)


def resolve_class_selection(
    selection_text: str | None,
    catalog: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Resolve IDs, names, selection keys, groups or 'all' to catalog entries.

    Examples: 'all', 'coco', 'license_plate,face', '0,2,80,81',
    'person,car,license_plate'. An empty value selects all 82 classes.
    """
    text = (selection_text or "").strip()
    if not text or text.casefold() == "all":
        return list(catalog)

    by_id = {int(item["global_class_id"]): item for item in catalog}
    by_key = {item["selection_key"].casefold(): item for item in catalog}
    by_name: dict[str, list[dict[str, Any]]] = {}
    for item in catalog:
        by_name.setdefault(item["class_name"].casefold(), []).append(item)

    selected: dict[int, dict[str, Any]] = {}
    tokens = [token.strip() for token in text.split(",") if token.strip()]

    for token in tokens:
        lowered = token.casefold()

        if lowered == "all":
            return list(catalog)

        if lowered in {"coco", "yolo", "yolo26", "general"}:
            matches = [item for item in catalog if item["source_model"] == "coco"]
        elif lowered in {"plate", "license_plate", "license-plate", "license plate"}:
            matches = [item for item in catalog if item["source_model"] == "license_plate"]
        elif lowered in {"face", "faces", "face_detection"}:
            matches = [item for item in catalog if item["source_model"] == "face_detection"]
        elif lowered in by_key:
            matches = [by_key[lowered]]
        elif token.isdigit():
            class_id = int(token)
            if class_id not in by_id:
                raise ValueError(f"Class ID {class_id} is outside the valid range 0–81.")
            matches = [by_id[class_id]]
        elif lowered in by_name:
            matches = by_name[lowered]
            if len(matches) > 1:
                labels = ", ".join(item["selection_key"] for item in matches)
                raise ValueError(f"'{token}' is ambiguous. Use one of: {labels}.")
        else:
            raise ValueError(
                f"Unknown class or group '{token}'. Use a global ID (0–81), "
                "class name, selection key, coco, license_plate, face, or all."
            )

        for item in matches:
            selected[int(item["global_class_id"])] = item

    return [selected[key] for key in sorted(selected)]
