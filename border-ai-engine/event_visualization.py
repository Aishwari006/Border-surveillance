"""Lightweight visual annotations for zone events."""
from __future__ import annotations

import cv2


_EVENT_COLORS = {
    "high": (0, 0, 255),
    "medium": (0, 165, 255),
    "low": (0, 200, 0),
}


def draw_event_annotations(frame, events: list[dict]):
    """Draw event points and a compact banner for events on the current frame."""
    if frame is None or not events:
        return frame

    height, width = frame.shape[:2]
    y = 12

    for event in events[:3]:
        color = _EVENT_COLORS.get(event.get("severity", "low"), (255, 255, 255))
        point = event.get("point_xy")
        if point and len(point) == 2:
            x0, y0 = int(round(point[0])), int(round(point[1]))
            if 0 <= x0 < width and 0 <= y0 < height:
                cv2.circle(frame, (x0, y0), 9, color, 2, cv2.LINE_AA)
                cv2.circle(frame, (x0, y0), 3, color, -1, cv2.LINE_AA)

        text = (
            f"{event.get('severity', 'low').upper()} | "
            f"{event.get('event_type', 'zone_event').replace('_', ' ').upper()} | "
            f"{event.get('class_name', 'object')} | "
            f"{event.get('zone_name', event.get('zone_id', 'zone'))}"
        )
        font = cv2.FONT_HERSHEY_SIMPLEX
        scale = 0.52
        thickness = 1
        (text_width, text_height), baseline = cv2.getTextSize(
            text, font, scale, thickness
        )
        box_width = min(width - 12, text_width + 18)
        box_height = text_height + baseline + 12
        left = 6
        top = y
        cv2.rectangle(frame, (left, top), (left + box_width, top + box_height), color, -1)
        cv2.putText(
            frame,
            text[: max(12, int((box_width - 12) / 8.0))],
            (left + 8, top + text_height + 4),
            font,
            scale,
            (255, 255, 255),
            thickness,
            cv2.LINE_AA,
        )
        y += box_height + 6
        if y > height - 24:
            break

    if len(events) > 3:
        cv2.putText(
            frame,
            f"+{len(events) - 3} more zone event(s)",
            (10, min(height - 10, y + 18)),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.5,
            (255, 255, 255),
            1,
            cv2.LINE_AA,
        )

    return frame
