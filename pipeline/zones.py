"""Zone polygon loading and supervision zone object creation."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Optional

import numpy as np
import supervision as sv

ZONE_POLYGONS_DIR = Path("data/zone_polygons")


def _load_zone_file(store_id: str, camera_id: str) -> Optional[dict]:
    """Load a zone polygon JSON file for a specific camera."""
    filename = f"{store_id}_{camera_id}.json"
    path = ZONE_POLYGONS_DIR / filename
    if not path.exists():
        return None
    with open(path) as f:
        return json.load(f)


def load_camera_zones(
    store_id: str,
    camera_id: str,
) -> dict:
    """Load zone definitions for a camera and return supervision objects.

    Returns:
        {
            "polygon_zones": {zone_id: sv.PolygonZone},
            "entry_lines": {zone_id: sv.LineZone},
            "frame_width": int,
            "frame_height": int,
        }
    """
    data = _load_zone_file(store_id, camera_id)
    if data is None:
        return {
            "polygon_zones": {},
            "entry_lines": {},
            "frame_width": 0,
            "frame_height": 0,
        }

    polygon_zones = {}
    for zone in data.get("zones", []):
        polygon = np.array(zone["polygon"], dtype=np.int32)
        pz = sv.PolygonZone(
            polygon=polygon,
            triggering_anchors=[sv.Position.BOTTOM_CENTER],
        )
        polygon_zones[zone["zone_id"]] = pz

    entry_lines = {}
    for line in data.get("entry_lines", []):
        start = sv.Point(x=line["start"][0], y=line["start"][1])
        end = sv.Point(x=line["end"][0], y=line["end"][1])
        lz = sv.LineZone(
            start=start,
            end=end,
            triggering_anchors=[sv.Position.BOTTOM_CENTER],
        )
        # Store direction metadata on the object for later use
        lz._in_direction = line.get("in_direction", "bottom_to_top")
        lz._zone_id = line.get("zone_id", "ENTRANCE")
        entry_lines[line["zone_id"]] = lz

    return {
        "polygon_zones": polygon_zones,
        "entry_lines": entry_lines,
        "frame_width": data.get("frame_width", 0),
        "frame_height": data.get("frame_height", 0),
    }


def check_zone_containment(
    polygon_zones: dict[str, sv.PolygonZone],
    detections: sv.Detections,
) -> dict[int, list[str]]:
    """Check which zones each detection is inside.

    Returns: {detection_index: [zone_ids_inside]}
    """
    result: dict[int, list[str]] = {}
    for i in range(len(detections)):
        result[i] = []

    for zone_id, pz in polygon_zones.items():
        mask = pz.trigger(detections=detections)
        for i, inside in enumerate(mask):
            if inside:
                result[i].append(zone_id)

    return result


def check_line_crossings(
    entry_lines: dict[str, sv.LineZone],
    detections: sv.Detections,
) -> list[tuple[int, str, str]]:
    """Check entry/exit line crossings.

    Returns: list of (tracker_id, zone_id, direction) for crossings detected this frame.
    """
    crossings = []
    for zone_id, lz in entry_lines.items():
        crossed_in, crossed_out = lz.trigger(detections=detections)
        for i, is_in in enumerate(crossed_in):
            if is_in:
                tracker_id = int(detections.tracker_id[i]) if detections.tracker_id is not None else i
                crossings.append((tracker_id, zone_id, "in"))
        for i, is_out in enumerate(crossed_out):
            if is_out:
                tracker_id = int(detections.tracker_id[i]) if detections.tracker_id is not None else i
                crossings.append((tracker_id, zone_id, "out"))

    return crossings
