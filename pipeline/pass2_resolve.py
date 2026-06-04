"""Pass 2: Per-store identity resolution.

All tracklets for a store -> cross-camera merge + re-entry detection -> ordered events.
"""

from __future__ import annotations

import logging
from collections import defaultdict
from datetime import datetime
from typing import Optional

import numpy as np

from pipeline.config import PipelineConfig
from pipeline.pass1_detect import load_tracklets
from pipeline.schemas import PersonIdentity, RawEvent, Tracklet
from pipeline.staff_classifier import classify_staff
from pipeline.utils import (
    cosine_similarity,
    deterministic_event_id,
    deterministic_visitor_id,
    pts_to_timestamp,
)

logger = logging.getLogger(__name__)


class UnionFind:
    """Union-Find for merging identity clusters."""

    def __init__(self):
        self.parent: dict[str, str] = {}

    def find(self, x: str) -> str:
        if x not in self.parent:
            self.parent[x] = x
        while self.parent[x] != x:
            self.parent[x] = self.parent[self.parent[x]]
            x = self.parent[x]
        return x

    def union(self, a: str, b: str):
        ra, rb = self.find(a), self.find(b)
        if ra != rb:
            self.parent[ra] = rb

    def groups(self) -> dict[str, list[str]]:
        result: dict[str, list[str]] = defaultdict(list)
        for x in self.parent:
            result[self.find(x)].append(x)
        return dict(result)


def _times_overlap(t1: Tracklet, t2: Tracklet) -> bool:
    """Check if two tracklets' time ranges overlap."""
    return t1.start_pts_ms <= t2.end_pts_ms and t2.start_pts_ms <= t1.end_pts_ms


def _cross_camera_merge(
    tracklets: list[Tracklet],
    threshold: float,
) -> UnionFind:
    """Merge tracklets from different cameras with overlapping times and similar embeddings."""
    uf = UnionFind()

    # Initialize all tracklets
    for t in tracklets:
        uf.find(t.tracklet_id)

    # Only compare tracklets from different cameras
    for i, t1 in enumerate(tracklets):
        if t1.embedding is None:
            continue
        e1 = np.array(t1.embedding)

        for j in range(i + 1, len(tracklets)):
            t2 = tracklets[j]
            if t2.embedding is None:
                continue

            # Must be different cameras
            if t1.camera_id == t2.camera_id:
                continue

            # Must overlap in time
            if not _times_overlap(t1, t2):
                continue

            e2 = np.array(t2.embedding)
            sim = cosine_similarity(e1, e2)

            if sim >= threshold:
                uf.union(t1.tracklet_id, t2.tracklet_id)
                logger.debug(f"  Merged {t1.tracklet_id} + {t2.tracklet_id} (sim={sim:.3f})")

    return uf


def _detect_reentries(
    identities: dict[str, PersonIdentity],
    tracklets: list[Tracklet],
    tracklet_map: dict[str, Tracklet],
    wall_clock_map: dict[str, datetime],
    config: PipelineConfig,
) -> dict[str, str]:
    """Detect re-entries by matching entry crossings against prior exits.

    Returns: {tracklet_id: matched_person_id} for re-entries.
    """
    reentry_map: dict[str, str] = {}

    # Build exit history per person
    person_exits: dict[str, list[tuple[float, datetime, list[float]]]] = {}

    for pid, identity in identities.items():
        for tid in identity.tracklet_ids:
            t = tracklet_map.get(tid)
            if t is None:
                continue
            for crossing in t.entry_crossings:
                if crossing.direction == "out":
                    wall = pts_to_timestamp(crossing.pts_ms, wall_clock_map[t.camera_id])
                    emb = t.embedding
                    if emb:
                        if pid not in person_exits:
                            person_exits[pid] = []
                        person_exits[pid].append((crossing.pts_ms, wall, emb))

    # Check entry crossings against exit history
    for t in sorted(tracklets, key=lambda x: x.start_pts_ms):
        has_entry = any(c.direction == "in" for c in t.entry_crossings)
        if not has_entry or t.embedding is None:
            continue

        entry_wall = pts_to_timestamp(t.start_pts_ms, wall_clock_map[t.camera_id])
        e_new = np.array(t.embedding)
        best_match: Optional[tuple[str, float]] = None

        for pid, exits in person_exits.items():
            for _, exit_wall, emb in exits:
                gap_minutes = (entry_wall - exit_wall).total_seconds() / 60.0
                if gap_minutes < config.reentry_window_min or gap_minutes > config.reentry_window_max:
                    continue

                sim = cosine_similarity(e_new, np.array(emb))
                if sim >= config.cosine_threshold:
                    if best_match is None or sim > best_match[1]:
                        best_match = (pid, sim)

        if best_match is not None:
            reentry_map[t.tracklet_id] = best_match[0]
            logger.debug(f"  Re-entry: {t.tracklet_id} -> person {best_match[0]} (sim={best_match[1]:.3f})")

    return reentry_map


def _build_events_for_tracklet(
    tracklet: Tracklet,
    visitor_id: str,
    is_staff: bool,
    wall_clock_start: datetime,
    is_reentry: bool = False,
) -> list[RawEvent]:
    """Convert a tracklet into API-compatible events."""
    events: list[RawEvent] = []

    # ENTRY or REENTRY event from entry line crossings
    for crossing in tracklet.entry_crossings:
        if crossing.direction == "in":
            event_type = "REENTRY" if is_reentry else "ENTRY"
            events.append(RawEvent(
                event_id=deterministic_event_id(
                    tracklet.store_id, tracklet.camera_id,
                    tracklet.tracklet_id, event_type, crossing.frame_idx,
                ),
                store_id=tracklet.store_id,
                camera_id=tracklet.camera_id,
                visitor_id=visitor_id,
                event_type=event_type,
                timestamp=pts_to_timestamp(crossing.pts_ms, wall_clock_start),
                zone_id=None,
                is_staff=is_staff,
                confidence=tracklet.best_confidence,
                tracklet_id=tracklet.tracklet_id,
            ))

    # EXIT events
    for crossing in tracklet.entry_crossings:
        if crossing.direction == "out":
            events.append(RawEvent(
                event_id=deterministic_event_id(
                    tracklet.store_id, tracklet.camera_id,
                    tracklet.tracklet_id, "EXIT", crossing.frame_idx,
                ),
                store_id=tracklet.store_id,
                camera_id=tracklet.camera_id,
                visitor_id=visitor_id,
                event_type="EXIT",
                timestamp=pts_to_timestamp(crossing.pts_ms, wall_clock_start),
                zone_id=None,
                is_staff=is_staff,
                confidence=tracklet.best_confidence,
                tracklet_id=tracklet.tracklet_id,
            ))

    # Zone transitions -> ZONE_ENTER, ZONE_DWELL, ZONE_EXIT
    for zt in tracklet.zone_transitions:
        # ZONE_ENTER
        events.append(RawEvent(
            event_id=deterministic_event_id(
                tracklet.store_id, tracklet.camera_id,
                tracklet.tracklet_id, "ZONE_ENTER", zt.enter_frame,
            ),
            store_id=tracklet.store_id,
            camera_id=tracklet.camera_id,
            visitor_id=visitor_id,
            event_type="ZONE_ENTER",
            timestamp=pts_to_timestamp(zt.enter_pts_ms, wall_clock_start),
            zone_id=zt.zone_id,
            is_staff=is_staff,
            confidence=tracklet.best_confidence,
            tracklet_id=tracklet.tracklet_id,
        ))

        # ZONE_DWELL (if they stayed long enough)
        dwell = zt.dwell_ms
        if dwell > 0:
            dwell_frame = zt.exit_frame if zt.exit_frame else zt.enter_frame
            dwell_pts = zt.exit_pts_ms if zt.exit_pts_ms else zt.enter_pts_ms
            events.append(RawEvent(
                event_id=deterministic_event_id(
                    tracklet.store_id, tracklet.camera_id,
                    tracklet.tracklet_id, "ZONE_DWELL", dwell_frame,
                ),
                store_id=tracklet.store_id,
                camera_id=tracklet.camera_id,
                visitor_id=visitor_id,
                event_type="ZONE_DWELL",
                timestamp=pts_to_timestamp(dwell_pts, wall_clock_start),
                zone_id=zt.zone_id,
                dwell_ms=dwell,
                is_staff=is_staff,
                confidence=tracklet.best_confidence,
                metadata={"sku_zone": zt.zone_id, "session_seq": 0},
                tracklet_id=tracklet.tracklet_id,
            ))

        # ZONE_EXIT
        if zt.exit_frame is not None:
            events.append(RawEvent(
                event_id=deterministic_event_id(
                    tracklet.store_id, tracklet.camera_id,
                    tracklet.tracklet_id, "ZONE_EXIT", zt.exit_frame,
                ),
                store_id=tracklet.store_id,
                camera_id=tracklet.camera_id,
                visitor_id=visitor_id,
                event_type="ZONE_EXIT",
                timestamp=pts_to_timestamp(zt.exit_pts_ms, wall_clock_start),
                zone_id=zt.zone_id,
                is_staff=is_staff,
                confidence=tracklet.best_confidence,
                tracklet_id=tracklet.tracklet_id,
            ))

        # BILLING_QUEUE_JOIN for billing zone entries
        if zt.zone_id == "BILLING":
            # Count current billing occupancy from other tracklets as queue_depth
            events.append(RawEvent(
                event_id=deterministic_event_id(
                    tracklet.store_id, tracklet.camera_id,
                    tracklet.tracklet_id, "BILLING_QUEUE_JOIN", zt.enter_frame,
                ),
                store_id=tracklet.store_id,
                camera_id=tracklet.camera_id,
                visitor_id=visitor_id,
                event_type="BILLING_QUEUE_JOIN",
                timestamp=pts_to_timestamp(zt.enter_pts_ms, wall_clock_start),
                zone_id="BILLING",
                is_staff=is_staff,
                confidence=tracklet.best_confidence,
                metadata={"queue_depth": 1, "session_seq": 0},
                tracklet_id=tracklet.tracklet_id,
            ))

    # Sort events by timestamp
    events.sort(key=lambda e: e.timestamp)

    # Assign session_seq
    for i, evt in enumerate(events):
        evt.session_seq = i + 1
        if evt.metadata and "session_seq" in evt.metadata:
            evt.metadata["session_seq"] = i + 1

    return events


def resolve_identities(store_id: str, config: PipelineConfig) -> list[RawEvent]:
    """Run Pass 2 identity resolution for a single store.

    1. Load all tracklets
    2. Cross-camera merge (same person, overlapping time, different cameras)
    3. Re-entry detection (same person returns after EXIT)
    4. Staff classification
    5. Emit ordered events
    """
    logger.info(f"=== Pass 2: Identity Resolution for {store_id} ===")

    # Load tracklets
    tracklets = load_tracklets(config.tracklets_dir, store_id)
    if not tracklets:
        logger.warning(f"No tracklets found for {store_id}")
        return []

    tracklet_map = {t.tracklet_id: t for t in tracklets}

    # Build wall_clock_start map from config
    wall_clock_map: dict[str, datetime] = {}
    for clip in config.clips_for_store(store_id):
        wall_clock_map[clip.camera_id] = clip.wall_clock_start

    # Step 1: Cross-camera merge
    logger.info("  Cross-camera merge...")
    uf = _cross_camera_merge(tracklets, config.cosine_threshold)
    groups = uf.groups()

    # Build person identities from merged groups
    identities: dict[str, PersonIdentity] = {}
    tracklet_to_person: dict[str, str] = {}

    for root, member_ids in groups.items():
        person_hash = ":".join(sorted(member_ids))
        vid = deterministic_visitor_id(person_hash)
        pid = f"PID_{root}"

        identity = PersonIdentity(
            person_id=pid,
            visitor_id=vid,
            tracklet_ids=member_ids,
        )

        # Collect embeddings
        for tid in member_ids:
            t = tracklet_map.get(tid)
            if t and t.embedding:
                identity.embeddings.append(t.embedding)
            tracklet_to_person[tid] = pid

        identities[pid] = identity

    logger.info(f"  {len(tracklets)} tracklets -> {len(identities)} identities")

    # Step 2: Re-entry detection
    logger.info("  Re-entry detection...")
    reentry_map = _detect_reentries(identities, tracklets, tracklet_map, wall_clock_map, config)
    logger.info(f"  Found {len(reentry_map)} re-entries")

    # Merge re-entries into existing identities
    for tid, matched_pid in reentry_map.items():
        if matched_pid in identities:
            identity = identities[matched_pid]
            if tid not in identity.tracklet_ids:
                identity.tracklet_ids.append(tid)
            t = tracklet_map.get(tid)
            if t and t.embedding:
                identity.embeddings.append(t.embedding)
            tracklet_to_person[tid] = matched_pid

    # Step 3: Staff classification (multi-signal: color + duration + position)
    logger.info("  Staff classification...")
    import cv2

    # Compute total video frames per camera for duration ratio
    total_frames_per_cam: dict[str, int] = {}
    for clip in config.clips_for_store(store_id):
        cap = cv2.VideoCapture(clip.video_path)
        if cap.isOpened():
            total_frames_per_cam[clip.camera_id] = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
            cap.release()

    for pid, identity in identities.items():
        best_crop = None
        max_duration_ratio = 0.0
        max_billing_ratio = 0.0

        for tid in identity.tracklet_ids:
            t = tracklet_map.get(tid)
            if t is None:
                continue

            # Get best crop
            if best_crop is None and t.first_crop_path:
                best_crop = cv2.imread(t.first_crop_path)

            # Duration ratio: tracklet frame span / total video frames
            total_cam_frames = total_frames_per_cam.get(t.camera_id, 1)
            if t.frames:
                span = t.frames[-1].frame_idx - t.frames[0].frame_idx + 1
                dur_ratio = span / max(total_cam_frames, 1)
                max_duration_ratio = max(max_duration_ratio, dur_ratio)

            # Billing zone ratio: fraction of frames in BILLING zone
            if t.frames:
                billing_frames = sum(
                    1 for f in t.frames if "BILLING" in f.zones_inside
                )
                bill_ratio = billing_frames / len(t.frames)
                max_billing_ratio = max(max_billing_ratio, bill_ratio)

        if best_crop is not None:
            identity.is_staff = classify_staff(
                best_crop, store_id,
                duration_ratio=max_duration_ratio,
                billing_zone_ratio=max_billing_ratio,
            )

    staff_count = sum(1 for i in identities.values() if i.is_staff)
    logger.info(f"  Staff classified: {staff_count}/{len(identities)}")

    # Step 4: Build events
    logger.info("  Building events...")
    all_events: list[RawEvent] = []

    for t in tracklets:
        pid = tracklet_to_person.get(t.tracklet_id)
        if pid is None:
            continue

        identity = identities[pid]
        wall_clock = wall_clock_map.get(t.camera_id)
        if wall_clock is None:
            continue

        is_reentry = t.tracklet_id in reentry_map

        events = _build_events_for_tracklet(
            tracklet=t,
            visitor_id=identity.visitor_id,
            is_staff=identity.is_staff,
            wall_clock_start=wall_clock,
            is_reentry=is_reentry,
        )
        all_events.extend(events)

    # Sort all events by timestamp globally
    all_events.sort(key=lambda e: e.timestamp)

    logger.info(f"  Generated {len(all_events)} events for {store_id}")
    logger.info(f"=== Pass 2 Complete for {store_id} ===")

    return all_events


def run_pass2(config: PipelineConfig) -> dict[str, list[RawEvent]]:
    """Run Pass 2 for all stores."""
    logger.info(f"=== Pass 2: Identity Resolution ({len(config.store_ids)} stores) ===")

    results = {}
    for store_id in config.store_ids:
        events = resolve_identities(store_id, config)
        results[store_id] = events

    return results
