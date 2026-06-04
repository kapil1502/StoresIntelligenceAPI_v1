"""Shared utilities: deterministic UUIDs, timestamp math, cosine similarity."""

from __future__ import annotations

import hashlib
import uuid
from datetime import datetime, timedelta

import numpy as np

# Namespace UUID for deterministic event IDs (fixed, arbitrary)
_NAMESPACE = uuid.UUID("a1b2c3d4-e5f6-7890-abcd-ef1234567890")


def deterministic_event_id(
    store_id: str,
    camera_id: str,
    tracklet_id: str,
    event_type: str,
    frame_idx: int,
) -> str:
    """Generate a deterministic UUID5 from pipeline composite key.

    Re-running the pipeline on the same video produces the same event_id,
    making ingestion idempotent with INSERT OR IGNORE.
    """
    key = f"{store_id}:{camera_id}:{tracklet_id}:{event_type}:{frame_idx}"
    return str(uuid.uuid5(_NAMESPACE, key))


def pts_to_timestamp(pts_ms: float, wall_clock_start: datetime) -> datetime:
    """Convert frame presentation timestamp (ms) to wall-clock datetime."""
    return wall_clock_start + timedelta(milliseconds=pts_ms)


def cosine_similarity(a: np.ndarray, b: np.ndarray) -> float:
    """Cosine similarity between two vectors. Returns 0.0 on degenerate input."""
    norm_a = np.linalg.norm(a)
    norm_b = np.linalg.norm(b)
    if norm_a == 0 or norm_b == 0:
        return 0.0
    return float(np.dot(a, b) / (norm_a * norm_b))


def bottom_center(bbox: tuple) -> tuple[float, float]:
    """Extract bottom-center anchor from (x1, y1, x2, y2) bounding box.

    Feet separate even when torsos overlap in doorways,
    making this more reliable for entry counting and zone containment.
    """
    x1, y1, x2, y2 = bbox
    return ((x1 + x2) / 2.0, y2)


def deterministic_visitor_id(person_hash: str) -> str:
    """Generate a VIS_xxxxxx visitor ID deterministically from a person identity hash."""
    h = hashlib.md5(person_hash.encode()).hexdigest()[:6]
    return f"VIS_{h}"
