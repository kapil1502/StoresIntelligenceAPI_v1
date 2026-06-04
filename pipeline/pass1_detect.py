"""Pass 1: Per-clip detection and tracking.

Video -> YOLOv10m detect -> ByteTrack track -> zone checks -> raw tracklets + OSNet embeddings.
"""

from __future__ import annotations

import json
import logging
from collections import defaultdict
from pathlib import Path
from typing import Optional

import cv2
import numpy as np
import supervision as sv
from ultralytics import YOLO

from pipeline.config import ClipConfig, PipelineConfig
from pipeline.reid import extract_crop, extract_embedding
from pipeline.schemas import (
    EntryCrossing,
    FrameRecord,
    Tracklet,
    ZoneTransition,
)
from pipeline.zones import check_line_crossings, check_zone_containment, load_camera_zones

logger = logging.getLogger(__name__)

# Minimum confidence to extract a crop for Re-ID embedding
CROP_CONF_THRESHOLD = 0.4


def process_clip(
    clip: ClipConfig,
    config: PipelineConfig,
) -> list[Tracklet]:
    """Process a single video clip through detection, tracking, and zone analysis.

    Returns a list of Tracklet objects with embeddings, zone transitions,
    and entry line crossings.
    """
    logger.info(f"Pass 1: Processing {clip.video_path} ({clip.store_id}/{clip.camera_id})")

    # Open video
    cap = cv2.VideoCapture(clip.video_path)
    if not cap.isOpened():
        logger.error(f"Failed to open video: {clip.video_path}")
        return []

    fps = cap.get(cv2.CAP_PROP_FPS) or 30.0
    total_frames = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
    frame_w = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH))
    frame_h = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))

    logger.info(f"  Video: {frame_w}x{frame_h}, {fps:.1f}fps, {total_frames} frames, stride={config.stride}")

    # Load YOLO model
    device = config.resolve_device()
    logger.info(f"  Loading YOLOv10m on device={device}...")
    model = YOLO("yolov10m.pt")

    # Initialize ByteTrack
    tracker = sv.ByteTrack(
        track_activation_threshold=0.25,
        lost_track_buffer=int(fps * 2),  # ~2 seconds
        minimum_matching_threshold=0.8,
        frame_rate=int(fps),
    )

    # Load zone definitions
    camera_zones = load_camera_zones(clip.store_id, clip.camera_id)
    polygon_zones = camera_zones["polygon_zones"]
    entry_lines = camera_zones["entry_lines"]

    logger.info(f"  Zones: {list(polygon_zones.keys())}, Entry lines: {list(entry_lines.keys())}")

    # Track state
    tracklets: dict[int, Tracklet] = {}  # bytetrack_id -> Tracklet
    track_zone_state: dict[int, set[str]] = defaultdict(set)  # current zones per track
    track_has_embedding: set[int] = set()
    frame_idx = 0
    processed = 0

    while True:
        ret, frame = cap.read()
        if not ret:
            break

        pts_ms = cap.get(cv2.CAP_PROP_POS_MSEC)

        # Apply stride
        if frame_idx % config.stride != 0:
            frame_idx += 1
            continue

        # Run YOLO detection (person class only, low conf for ByteTrack second pass)
        results = model(frame, classes=[0], conf=config.conf_threshold, verbose=False, device=device)
        detections = sv.Detections.from_ultralytics(results[0])

        if len(detections) == 0:
            frame_idx += 1
            processed += 1
            continue

        # Update tracker
        tracked = tracker.update_with_detections(detections)

        if len(tracked) == 0:
            frame_idx += 1
            processed += 1
            continue

        # Check zone containment
        zone_map = check_zone_containment(polygon_zones, tracked)

        # Check entry line crossings
        crossings = check_line_crossings(entry_lines, tracked)

        # Process each tracked detection
        for det_idx in range(len(tracked)):
            track_id = int(tracked.tracker_id[det_idx])
            bbox = tuple(tracked.xyxy[det_idx].tolist())
            conf = float(tracked.confidence[det_idx])
            zones_inside = zone_map.get(det_idx, [])

            # Create or update tracklet
            if track_id not in tracklets:
                tracklets[track_id] = Tracklet(
                    tracklet_id=f"{clip.camera_id}_{track_id}",
                    store_id=clip.store_id,
                    camera_id=clip.camera_id,
                    camera_type=clip.camera_type,
                )

            t = tracklets[track_id]

            # Record frame
            t.frames.append(FrameRecord(
                frame_idx=frame_idx,
                pts_ms=pts_ms,
                bbox=bbox,
                confidence=conf,
                zones_inside=zones_inside,
            ))

            if conf > t.best_confidence:
                t.best_confidence = conf

            # Extract Re-ID embedding on first confident detection
            if track_id not in track_has_embedding and conf >= CROP_CONF_THRESHOLD:
                crop = extract_crop(frame, bbox)
                if crop is not None:
                    embedding = extract_embedding(crop, device=device)
                    if embedding is not None:
                        t.embedding = embedding.tolist()
                        track_has_embedding.add(track_id)

                    # Save first crop path
                    crop_dir = config.output_dir / "tracklet_crops"
                    crop_dir.mkdir(parents=True, exist_ok=True)
                    crop_path = crop_dir / f"{t.tracklet_id}.jpg"
                    cv2.imwrite(str(crop_path), crop)
                    t.first_crop_path = str(crop_path)

            # Track zone transitions
            current_zones = set(zones_inside)
            prev_zones = track_zone_state[track_id]

            # Zone enters
            for zone_id in current_zones - prev_zones:
                t.zone_transitions.append(ZoneTransition(
                    zone_id=zone_id,
                    enter_frame=frame_idx,
                    enter_pts_ms=pts_ms,
                ))

            # Zone exits
            for zone_id in prev_zones - current_zones:
                # Find the open transition and close it
                for zt in reversed(t.zone_transitions):
                    if zt.zone_id == zone_id and zt.exit_frame is None:
                        zt.exit_frame = frame_idx
                        zt.exit_pts_ms = pts_ms
                        break

            track_zone_state[track_id] = current_zones

        # Record entry line crossings
        for track_id, zone_id, direction in crossings:
            if track_id in tracklets:
                tracklets[track_id].entry_crossings.append(EntryCrossing(
                    frame_idx=frame_idx,
                    pts_ms=pts_ms,
                    direction=direction,
                    zone_id=zone_id,
                ))

        frame_idx += 1
        processed += 1

        if processed % 500 == 0:
            logger.info(f"  Processed {processed} frames ({frame_idx}/{total_frames}), "
                        f"active tracks: {len(tracklets)}")

    cap.release()

    # Close any open zone transitions
    for t in tracklets.values():
        for zt in t.zone_transitions:
            if zt.exit_frame is None and t.frames:
                zt.exit_frame = t.frames[-1].frame_idx
                zt.exit_pts_ms = t.frames[-1].pts_ms

    # For entry cameras: infer entry/exit from trajectory when line crossings fail.
    # YOLO often can't detect people through glass doors, so they appear only once
    # inside. We determine direction from vertical movement of the bottom-center anchor.
    if clip.camera_type == "entry":
        _infer_entry_exit_from_trajectory(tracklets, entry_lines, clip)

    result = list(tracklets.values())
    logger.info(f"  Done: {processed} frames processed, {len(result)} tracklets extracted, "
                f"{len(track_has_embedding)} with embeddings")

    return result


def _infer_entry_exit_from_trajectory(
    tracklets: dict[int, Tracklet],
    entry_lines: dict[str, object],
    clip: ClipConfig,
):
    """Infer ENTRY/EXIT from tracklet trajectory when line crossings weren't detected.

    In overhead entry cameras, people entering move top-to-bottom (increasing Y)
    and people leaving move bottom-to-top (decreasing Y). We use the Y-movement
    of each tracklet's bottom-center anchor to determine direction.
    """
    # Get the entry line Y and zone_id
    line_y = None
    zone_id = "ENTRANCE"
    for zid, lz in entry_lines.items():
        zone_id = zid
        try:
            line_y = (lz.vector.start.y + lz.vector.end.y) / 2
        except AttributeError:
            pass
        break

    inferred = 0
    for track_id, t in tracklets.items():
        if t.entry_crossings or len(t.frames) < 2:
            continue

        first_y = t.frames[0].bbox[3]   # y2 (bottom of bbox)
        last_y = t.frames[-1].bbox[3]
        y_delta = last_y - first_y

        first_pts = t.frames[0].pts_ms
        last_pts = t.frames[-1].pts_ms

        if abs(y_delta) < 20:
            # Minimal movement — generate both entry and exit (short visit / passerby)
            t.entry_crossings.append(EntryCrossing(
                frame_idx=t.frames[0].frame_idx, pts_ms=first_pts,
                direction="in", zone_id=zone_id,
            ))
            t.entry_crossings.append(EntryCrossing(
                frame_idx=t.frames[-1].frame_idx, pts_ms=last_pts,
                direction="out", zone_id=zone_id,
            ))
        elif y_delta > 0:
            # Moving downward (away from glass door into store) → ENTRY
            t.entry_crossings.append(EntryCrossing(
                frame_idx=t.frames[0].frame_idx, pts_ms=first_pts,
                direction="in", zone_id=zone_id,
            ))
        else:
            # Moving upward (toward glass door) → EXIT
            t.entry_crossings.append(EntryCrossing(
                frame_idx=t.frames[-1].frame_idx, pts_ms=last_pts,
                direction="out", zone_id=zone_id,
            ))
        inferred += 1

    if inferred:
        logger.info(f"  Inferred {inferred} entry/exit events from trajectory analysis")


def save_tracklets(tracklets: list[Tracklet], output_dir: Path, store_id: str, camera_id: str):
    """Save tracklets to JSONL file."""
    output_dir.mkdir(parents=True, exist_ok=True)
    path = output_dir / f"{store_id}_{camera_id}.jsonl"

    with open(path, "w") as f:
        for t in tracklets:
            f.write(json.dumps(t.to_dict()) + "\n")

    logger.info(f"  Saved {len(tracklets)} tracklets to {path}")


def load_tracklets(tracklets_dir: Path, store_id: str) -> list[Tracklet]:
    """Load all tracklets for a store from JSONL files."""
    tracklets = []
    pattern = f"{store_id}_*.jsonl"

    for path in sorted(tracklets_dir.glob(pattern)):
        with open(path) as f:
            for line in f:
                line = line.strip()
                if line:
                    tracklets.append(Tracklet.from_dict(json.loads(line)))

    logger.info(f"Loaded {len(tracklets)} tracklets for {store_id}")
    return tracklets


def run_pass1(config: PipelineConfig):
    """Run Pass 1 on all clips."""
    logger.info(f"=== Pass 1: Detection & Tracking ({len(config.clips)} clips) ===")

    for clip in config.clips:
        tracklets = process_clip(clip, config)
        save_tracklets(tracklets, config.tracklets_dir, clip.store_id, clip.camera_id)

    logger.info("=== Pass 1 Complete ===")
