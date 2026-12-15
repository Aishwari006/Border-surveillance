from __future__ import annotations

import argparse
from pathlib import Path

import cv2

from camera_registry import CameraRegistry
from class_catalog import (
    load_class_catalog_from_weights,
    print_class_catalog,
    resolve_class_selection,
)
from config import CAMERA_CONFIG_DIR, PROJECT_ROOT
from zone_manager import ZoneManager
from zone_visualization import draw_zones


MAX_DISPLAY_WIDTH = 1280
MAX_DISPLAY_HEIGHT = 760


def parse_args():
    parser = argparse.ArgumentParser(
        description="Register a CCTV camera and draw its persistent polygon zones."
    )
    parser.add_argument(
        "--camera-id",
        default=None,
        help="Stable camera identifier, e.g. CAM_001.",
    )
    parser.add_argument(
        "--list-classes",
        action="store_true",
        help="Load the three local checkpoints and print all available classes.",
    )
    parser.add_argument(
        "--video",
        default=str(PROJECT_ROOT / "test_videos" / "border.mp4"),
        help="A representative video/frame from this camera.",
    )
    parser.add_argument(
        "--frame-index",
        type=int,
        default=0,
        help="Frame to use for zone drawing (default: 0, the first frame).",
    )
    parser.add_argument(
        "--camera-name",
        default=None,
        help="Human-readable camera name. Asked interactively if omitted.",
    )
    parser.add_argument(
        "--location",
        default="",
        help="Physical/logical camera location.",
    )
    return parser.parse_args()


def read_video_metadata(video_path: Path, frame_index: int = 0):
    if not video_path.is_file():
        raise FileNotFoundError(f"Video not found: {video_path}")
    if frame_index < 0:
        raise ValueError("frame_index cannot be negative.")

    capture = cv2.VideoCapture(str(video_path))
    if not capture.isOpened():
        raise RuntimeError(f"Unable to open video: {video_path}")

    fps = capture.get(cv2.CAP_PROP_FPS)
    width = int(capture.get(cv2.CAP_PROP_FRAME_WIDTH))
    height = int(capture.get(cv2.CAP_PROP_FRAME_HEIGHT))
    total_frames = int(capture.get(cv2.CAP_PROP_FRAME_COUNT))

    if frame_index >= total_frames:
        capture.release()
        raise ValueError(
            f"Requested frame {frame_index}, but the video has "
            f"{total_frames} frames."
        )

    capture.set(cv2.CAP_PROP_POS_FRAMES, frame_index)
    success, frame = capture.read()
    capture.release()

    if not success or frame is None:
        raise RuntimeError(f"Could not read frame {frame_index} from the video.")

    if width <= 0 or height <= 0:
        raise RuntimeError("Video has invalid frame dimensions.")

    return frame, width, height, fps


def draw_editor_frame(base_frame, existing_zones, points, scale):
    display = cv2.resize(
        base_frame,
        None,
        fx=scale,
        fy=scale,
        interpolation=cv2.INTER_AREA if scale < 1 else cv2.INTER_LINEAR,
    )

    display = draw_zones(display, existing_zones, fill_alpha=0.10)

    display_points = [
        (int(round(x * scale)), int(round(y * scale)))
        for x, y in points
    ]

    for point in display_points:
        cv2.circle(display, point, 5, (255, 255, 0), -1)

    if len(display_points) >= 2:
        for index in range(len(display_points) - 1):
            cv2.line(
                display,
                display_points[index],
                display_points[index + 1],
                (255, 255, 0),
                2,
                cv2.LINE_AA,
            )

    if len(display_points) >= 3:
        cv2.line(
            display,
            display_points[-1],
            display_points[0],
            (255, 255, 0),
            1,
            cv2.LINE_AA,
        )

    instructions = [
        "LEFT CLICK: add point | RIGHT CLICK: undo last point",
        "ENTER: finish polygon | ESC: cancel current polygon",
        f"Points: {len(points)} | Existing zones: {len(existing_zones)}",
    ]

    for index, instruction in enumerate(instructions):
        y = 24 + index * 25
        cv2.putText(
            display,
            instruction,
            (12, y),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.58,
            (255, 255, 255),
            2,
            cv2.LINE_AA,
        )

    return display


def prompt_zone_metadata(class_catalog):
    name = input("Zone name (e.g. Main Gate Restricted Area): ").strip()
    while not name:
        print("Zone name cannot be empty.")
        name = input("Zone name: ").strip()

    allowed_types = {"restricted", "monitored", "permitted"}
    zone_type = input(
        "Zone type [restricted/monitored/permitted] (default restricted): "
    ).strip().lower() or "restricted"

    while zone_type not in allowed_types:
        print(f"Choose one of: {', '.join(sorted(allowed_types))}")
        zone_type = input("Zone type: ").strip().lower()

    print("\nChoose which detection classes this zone should monitor.")
    print("You can enter:")
    print("  all                         -> all 82 classes")
    print("  coco                       -> all 80 YOLO26 COCO classes")
    print("  license_plate,face         -> both specialist classes")
    print("  0,2,5,80,81               -> selected global class IDs")
    print("  person,car,license_plate  -> selected class names")
    print("Press Enter to select all 82 classes by default.\n")

    while True:
        selection_text = input("Monitored classes [all]: ").strip()
        try:
            selected_classes = resolve_class_selection(
                selection_text,
                class_catalog,
            )
            break
        except ValueError as exc:
            print(f"Invalid class selection: {exc}")

    print(f"Selected {len(selected_classes)} class(es):")
    for item in selected_classes:
        print(
            f"  [{item['global_class_id']:02d}] {item['class_name']} "
            f"({item['source_model']})"
        )

    return name, zone_type, selected_classes


def main():
    args = parse_args()

    # Read the actual class names from the local model checkpoints. This keeps
    # the zone editor synchronized with the three models used by the pipeline.
    class_catalog = load_class_catalog_from_weights()
    if args.list_classes:
        print_class_catalog(class_catalog)
        return

    if not args.camera_id:
        raise ValueError("--camera-id is required unless --list-classes is used.")

    print_class_catalog(class_catalog)

    video_path = Path(args.video).expanduser().resolve()
    frame, width, height, fps = read_video_metadata(
        video_path,
        args.frame_index,
    )

    registry = CameraRegistry(CAMERA_CONFIG_DIR)
    zone_manager = ZoneManager(CAMERA_CONFIG_DIR)

    camera = registry.get_camera(args.camera_id)

    if camera is None:
        camera_name = args.camera_name or input(
            f"Name for new camera {args.camera_id}: "
        ).strip()
        if not camera_name:
            raise ValueError("Camera name cannot be empty.")

        camera = registry.register_camera(
            camera_id=args.camera_id,
            name=camera_name,
            location=args.location,
            frame_width=width,
            frame_height=height,
            fps=fps,
            description=(
                f"Calibration video: {video_path.name}; "
                f"calibration frame: {args.frame_index}"
            ),
        )
        print(f"Registered camera: {args.camera_id}")
    else:
        print(f"Using existing camera: {camera['camera_id']} - {camera['name']}")
        old_ratio = camera["frame_width"] / camera["frame_height"]
        new_ratio = width / height
        if abs(old_ratio - new_ratio) > 0.01:
            raise ValueError(
                "The selected video has a different aspect ratio from the "
                "camera's registered calibration frame. Do not reuse the old "
                "zones blindly. Recalibrate this camera or use a new camera_id."
            )

    zones = zone_manager.list_zones(args.camera_id)

    scale = min(
        1.0,
        MAX_DISPLAY_WIDTH / width,
        MAX_DISPLAY_HEIGHT / height,
    )

    window_name = f"Camera Zone Editor - {args.camera_id}"
    points: list[tuple[int, int]] = []

    def on_mouse(event, x, y, flags, userdata):
        if event == cv2.EVENT_LBUTTONDOWN:
            original_x = int(round(x / scale))
            original_y = int(round(y / scale))
            original_x = min(width - 1, max(0, original_x))
            original_y = min(height - 1, max(0, original_y))
            points.append((original_x, original_y))

        elif event == cv2.EVENT_RBUTTONDOWN and points:
            points.pop()

    cv2.namedWindow(window_name, cv2.WINDOW_AUTOSIZE)
    cv2.setMouseCallback(window_name, on_mouse)

    print("\nDraw one polygon at a time.")
    print("Left-click to add vertices; right-click to undo.")
    print("Press ENTER when you have at least 3 points.")
    print("Press ESC to cancel the current polygon.\n")

    try:
        while True:
            display = draw_editor_frame(frame, zones, points, scale)
            cv2.imshow(window_name, display)
            key = cv2.waitKey(20) & 0xFF

            if key == 27:  # ESC
                print("Cancelled current polygon.")
                break

            if key in (10, 13):  # ENTER
                if len(points) < 3:
                    print("A polygon needs at least three points.")
                    continue

                name, zone_type, monitored_classes = prompt_zone_metadata(class_catalog)

                zone = zone_manager.add_zone_from_pixels(
                    camera_id=args.camera_id,
                    name=name,
                    zone_type=zone_type,
                    polygon_pixels=points,
                    frame_width=width,
                    frame_height=height,
                    monitored_classes=monitored_classes,
                )

                zones = zone_manager.list_zones(args.camera_id)
                print(
                    f"Saved {zone['zone_id']} - {zone['name']} "
                    f"({zone['zone_type']})."
                )

                points.clear()
                add_another = input("Add another zone for this camera? [y/N]: ")
                if add_another.strip().lower() != "y":
                    break

    finally:
        cv2.destroyAllWindows()

    final_config = zone_manager.get_config(args.camera_id)
    print("\nCamera zone configuration saved.")
    print(f"Camera ID: {args.camera_id}")
    print(f"Zones: {len(final_config['zones'])}")
    print(f"Zone configuration version: {final_config['config_version']}")
    print(
        "Configuration file: "
        f"{CAMERA_CONFIG_DIR / args.camera_id / 'zones.json'}"
    )


if __name__ == "__main__":
    main()
