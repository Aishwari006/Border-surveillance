from collections import defaultdict, deque

from config import TRAJECTORY_LENGTH, VEHICLE_CLASSES

track_history = defaultdict(lambda: deque(maxlen=TRAJECTORY_LENGTH))
track_registry = {}


def associate_plates_with_vehicles(plates, objects):
    """
    Associate a plate with a tracked vehicle when the center
    of the plate bounding box lies inside the vehicle box.

    If multiple vehicles contain the center, select the
    smallest containing vehicle bounding box.
    """
    tracked_vehicles = [
        obj for obj in objects
        if (
            obj["class_name"] in VEHICLE_CLASSES
            and obj["track_id"] is not None
        )
    ]

    for plate in plates:
        px1, py1, px2, py2 = plate["bbox_xyxy"]
        plate_center_x = (px1 + px2) / 2
        plate_center_y = (py1 + py2) / 2

        candidates = []

        for vehicle in tracked_vehicles:
            vx1, vy1, vx2, vy2 = vehicle["bbox_xyxy"]

            is_inside = (
                vx1 <= plate_center_x <= vx2
                and vy1 <= plate_center_y <= vy2
            )

            if is_inside:
                area = (vx2 - vx1) * (vy2 - vy1)
                candidates.append((area, vehicle))

        if candidates:
            _, matched_vehicle = min(candidates, key=lambda item: item[0])

            plate["vehicle_track_id"] = matched_vehicle["track_id"]
            plate["associated_vehicle_class"] = matched_vehicle["class_name"]
            plate["association_method"] = "plate_center_inside_vehicle_bbox"

    return plates


def update_track_history(objects, frame_index, timestamp):
    for obj in objects:
        track_id = obj["track_id"]

        if track_id is None:
            continue

        key = (obj["class_name"], track_id)
        x, y = obj["footpoint"]

        track_history[key].append((int(x), int(y)))

        if key not in track_registry:
            track_registry[key] = {
                "track_id": track_id,
                "class_name": obj["class_name"],
                "first_frame": frame_index,
                "last_frame": frame_index,
                "first_timestamp": timestamp,
                "last_timestamp": timestamp,
                "observations": 0
            }

        record = track_registry[key]
        record["last_frame"] = frame_index
        record["last_timestamp"] = timestamp
        record["observations"] += 1


def reset_tracking_state():
    track_history.clear()
    track_registry.clear()
