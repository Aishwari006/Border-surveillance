from __future__ import annotations

import cv2
import numpy as np

from zone_manager import normalized_to_pixels


ZONE_COLORS = {
    "restricted": (0, 0, 255),   # Red (BGR)
    "monitored": (0, 165, 255),  # Orange (BGR)
    "permitted": (0, 180, 0),    # Green (BGR)
}


def draw_zones(frame, zones, fill_alpha: float = 0.12):
    """
    Draw normalized camera zones over a frame.

    This is a visualization/validation step only. It does not generate
    intrusion events or make threat decisions.
    """
    if frame is None or not zones:
        return frame

    if not 0.0 <= fill_alpha <= 1.0:
        raise ValueError("fill_alpha must be between 0 and 1.")

    height, width = frame.shape[:2]
    output = frame.copy()
    overlay = output.copy()

    for zone in zones:
        if not zone.get("enabled", True):
            continue

        points = normalized_to_pixels(
            zone["polygon_normalized"],
            width,
            height,
        )
        polygon = np.asarray(points, dtype=np.int32).reshape((-1, 1, 2))
        color = ZONE_COLORS.get(
            zone.get("zone_type", "monitored"),
            (255, 255, 255),
        )

        cv2.fillPoly(overlay, [polygon], color)

    output = cv2.addWeighted(
        overlay,
        fill_alpha,
        output,
        1.0 - fill_alpha,
        0,
    )

    for zone in zones:
        if not zone.get("enabled", True):
            continue

        points = normalized_to_pixels(
            zone["polygon_normalized"],
            width,
            height,
        )
        polygon = np.asarray(points, dtype=np.int32).reshape((-1, 1, 2))
        color = ZONE_COLORS.get(
            zone.get("zone_type", "monitored"),
            (255, 255, 255),
        )

        cv2.polylines(
            output,
            [polygon],
            isClosed=True,
            color=color,
            thickness=2,
            lineType=cv2.LINE_AA,
        )

        center_x = int(sum(point[0] for point in points) / len(points))
        center_y = int(sum(point[1] for point in points) / len(points))
        label = f'{zone.get("name", zone["zone_id"])} ({zone.get("zone_type", "zone")})'

        cv2.putText(
            output,
            label,
            (max(5, center_x), max(20, center_y)),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.55,
            color,
            2,
            cv2.LINE_AA,
        )

    return output


RESTRICTED_OBJECT_COLOR = (0, 0, 255)  # Red in OpenCV's BGR order.


def _point_inside_restricted_zone(point, restricted_polygons) -> bool:
    point_xy = (float(point[0]), float(point[1]))
    return any(
        cv2.pointPolygonTest(polygon, point_xy, False) >= 0
        for polygon in restricted_polygons
    )


def _draw_restricted_box(frame, item, label: str) -> None:
    """Draw a prominent red box/tag without changing the detector output."""
    height, width = frame.shape[:2]
    x1, y1, x2, y2 = map(int, item["bbox_xyxy"])
    x1 = min(width - 1, max(0, x1))
    x2 = min(width - 1, max(0, x2))
    y1 = min(height - 1, max(0, y1))
    y2 = min(height - 1, max(0, y2))
    if x2 <= x1 or y2 <= y1:
        return

    color = RESTRICTED_OBJECT_COLOR
    cv2.rectangle(frame, (x1, y1), (x2, y2), color, 3, cv2.LINE_AA)

    display_label = f"RESTRICTED | {label}"[:90]
    font = cv2.FONT_HERSHEY_SIMPLEX
    scale = 0.48
    thickness = 1
    (text_width, text_height), baseline = cv2.getTextSize(
        display_label, font, scale, thickness
    )
    label_top = max(0, y1 - text_height - baseline - 8)
    label_bottom = min(height - 1, label_top + text_height + baseline + 8)
    label_right = min(width - 1, x1 + text_width + 8)
    cv2.rectangle(
        frame, (x1, label_top), (label_right, label_bottom), color, -1
    )
    text_y = min(height - 2, label_bottom - baseline - 3)
    cv2.putText(
        frame,
        display_label,
        (x1 + 4, max(text_height + 2, text_y)),
        font,
        scale,
        (255, 255, 255),
        thickness,
        cv2.LINE_AA,
    )


def draw_restricted_zone_objects(frame, zones, objects, plates, faces):
    """Highlight detections whose reference point lies in a restricted zone.

    Tracked COCO objects and associated vehicles use their footpoint, which
    approximates ground contact. Faces and unassociated plate boxes use their
    box center. A plate associated with a vehicle is also highlighted whenever
    that vehicle's track is inside a restricted zone.
    """
    if frame is None or not zones:
        return frame

    height, width = frame.shape[:2]
    restricted_polygons = []
    for zone in zones:
        if not zone.get("enabled", True) or zone.get("zone_type") != "restricted":
            continue
        points = normalized_to_pixels(
            zone["polygon_normalized"], width, height
        )
        restricted_polygons.append(
            np.asarray(points, dtype=np.int32).reshape((-1, 1, 2))
        )

    if not restricted_polygons:
        return frame

    restricted_vehicle_track_ids = set()

    for obj in objects or []:
        footpoint = obj.get("footpoint")
        if footpoint is None:
            x1, y1, x2, y2 = map(float, obj["bbox_xyxy"])
            point = ((x1 + x2) / 2.0, y2)
        else:
            point = (float(footpoint[0]), float(footpoint[1]))

        if _point_inside_restricted_zone(point, restricted_polygons):
            track_id = obj.get("track_id")
            if track_id is not None:
                restricted_vehicle_track_ids.add(int(track_id))
            label = str(obj.get("class_name", "object"))
            if track_id is not None:
                label += f" ID:{int(track_id)}"
            _draw_restricted_box(frame, obj, label)

    for plate in plates or []:
        vehicle_track_id = plate.get("vehicle_track_id")
        x1, y1, x2, y2 = map(float, plate["bbox_xyxy"])
        center = ((x1 + x2) / 2.0, (y1 + y2) / 2.0)
        associated_vehicle_inside = (
            vehicle_track_id is not None
            and int(vehicle_track_id) in restricted_vehicle_track_ids
        )
        if associated_vehicle_inside or _point_inside_restricted_zone(
            center, restricted_polygons
        ):
            registration = str(plate.get("registration_number") or "Unknown")
            _draw_restricted_box(frame, plate, f"license_plate {registration}")

    for face in faces or []:
        x1, y1, x2, y2 = map(float, face["bbox_xyxy"])
        center = ((x1 + x2) / 2.0, (y1 + y2) / 2.0)
        if _point_inside_restricted_zone(center, restricted_polygons):
            _draw_restricted_box(frame, face, "face detection")

    return frame


def draw_zone_occupancy(
    frame,
    crowd_zone_summaries: list[dict],
    vehicle_zone_summaries: list[dict],
):
    """Display people/vehicle counts for zones that are in the active class scope."""
    if frame is None:
        return frame

    crowd_by_zone = {str(item["zone_id"]): item for item in crowd_zone_summaries}
    vehicle_by_zone = {str(item["zone_id"]): item for item in vehicle_zone_summaries}
    zone_ids = list(dict.fromkeys([*crowd_by_zone.keys(), *vehicle_by_zone.keys()]))
    if not zone_ids:
        return frame

    rows = []
    for zone_id in zone_ids:
        crowd_item = crowd_by_zone.get(zone_id, {})
        vehicle_item = vehicle_by_zone.get(zone_id, {})
        zone_name = crowd_item.get(
            "zone_name", vehicle_item.get("zone_name", zone_id)
        )
        person_count = int(crowd_item.get("person_count", 0))
        vehicle_count = int(vehicle_item.get("vehicle_count", 0))
        stopped_count = sum(
            1 for vehicle in vehicle_item.get("vehicles", [])
            if vehicle.get("is_stationary", False)
        )
        rows.append(
            f"{zone_name} | People: {person_count} | Vehicles: {vehicle_count} "
            f"| Stopped: {stopped_count}"
        )

    height, width = frame.shape[:2]
    if width < 30 or height < 25:
        return frame

    font = cv2.FONT_HERSHEY_SIMPLEX
    scale = 0.48
    line_height = 23
    rows_to_draw = rows[:8]
    text_width = max(cv2.getTextSize(row[:120], font, scale, 1)[0][0] for row in rows_to_draw)
    panel_width = min(width - 12, text_width + 20)
    panel_height = min(height - 12, line_height * len(rows_to_draw) + 12)

    overlay = frame.copy()
    cv2.rectangle(
        overlay, (6, 6), (6 + panel_width, 6 + panel_height), (20, 20, 20), -1
    )
    cv2.addWeighted(overlay, 0.60, frame, 0.40, 0, frame)

    for index, row in enumerate(rows_to_draw):
        y = min(height - 4, 6 + 20 + index * line_height)
        cv2.putText(
            frame, row[:120], (14, y), font, scale,
            (255, 255, 255), 1, cv2.LINE_AA,
        )

    if len(rows) > 8:
        cv2.putText(
            frame,
            f"+{len(rows) - 8} more zones",
            (14, min(height - 4, 6 + panel_height - 5)),
            font,
            scale,
            (255, 255, 255),
            1,
            cv2.LINE_AA,
        )
    return frame
