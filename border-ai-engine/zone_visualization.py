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
