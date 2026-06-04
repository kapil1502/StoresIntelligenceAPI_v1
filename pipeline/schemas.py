"""Intermediate data schemas for the detection pipeline."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Optional


@dataclass
class FrameRecord:
    """Single frame observation for a tracked person."""
    frame_idx: int
    pts_ms: float
    bbox: tuple[float, float, float, float]  # x1, y1, x2, y2
    confidence: float
    zones_inside: list[str] = field(default_factory=list)


@dataclass
class EntryCrossing:
    """Record of a person crossing an entry line."""
    frame_idx: int
    pts_ms: float
    direction: str  # "in" or "out"
    zone_id: str  # typically "ENTRANCE"


@dataclass
class ZoneTransition:
    """A single zone visit: enter -> dwell -> exit."""
    zone_id: str
    enter_frame: int
    enter_pts_ms: float
    exit_frame: Optional[int] = None
    exit_pts_ms: Optional[float] = None

    @property
    def dwell_ms(self) -> int:
        if self.exit_pts_ms is not None and self.enter_pts_ms is not None:
            return int(self.exit_pts_ms - self.enter_pts_ms)
        return 0


@dataclass
class Tracklet:
    """Raw per-camera tracklet output from Pass 1."""
    tracklet_id: str  # "{camera_id}_{bytetrack_id}"
    store_id: str
    camera_id: str
    camera_type: str
    embedding: Optional[list[float]] = None  # 512-dim OSNet embedding
    frames: list[FrameRecord] = field(default_factory=list)
    entry_crossings: list[EntryCrossing] = field(default_factory=list)
    zone_transitions: list[ZoneTransition] = field(default_factory=list)
    first_crop_path: Optional[str] = None
    best_confidence: float = 0.0

    @property
    def start_pts_ms(self) -> float:
        return self.frames[0].pts_ms if self.frames else 0.0

    @property
    def end_pts_ms(self) -> float:
        return self.frames[-1].pts_ms if self.frames else 0.0

    def to_dict(self) -> dict:
        return {
            "tracklet_id": self.tracklet_id,
            "store_id": self.store_id,
            "camera_id": self.camera_id,
            "camera_type": self.camera_type,
            "embedding": self.embedding,
            "frames": [
                {
                    "frame_idx": f.frame_idx,
                    "pts_ms": f.pts_ms,
                    "bbox": list(f.bbox),
                    "confidence": f.confidence,
                    "zones_inside": f.zones_inside,
                }
                for f in self.frames
            ],
            "entry_crossings": [
                {
                    "frame_idx": c.frame_idx,
                    "pts_ms": c.pts_ms,
                    "direction": c.direction,
                    "zone_id": c.zone_id,
                }
                for c in self.entry_crossings
            ],
            "zone_transitions": [
                {
                    "zone_id": z.zone_id,
                    "enter_frame": z.enter_frame,
                    "enter_pts_ms": z.enter_pts_ms,
                    "exit_frame": z.exit_frame,
                    "exit_pts_ms": z.exit_pts_ms,
                }
                for z in self.zone_transitions
            ],
            "first_crop_path": self.first_crop_path,
            "best_confidence": self.best_confidence,
        }

    @classmethod
    def from_dict(cls, d: dict) -> Tracklet:
        t = cls(
            tracklet_id=d["tracklet_id"],
            store_id=d["store_id"],
            camera_id=d["camera_id"],
            camera_type=d["camera_type"],
            embedding=d.get("embedding"),
            first_crop_path=d.get("first_crop_path"),
            best_confidence=d.get("best_confidence", 0.0),
        )
        t.frames = [
            FrameRecord(
                frame_idx=f["frame_idx"],
                pts_ms=f["pts_ms"],
                bbox=tuple(f["bbox"]),
                confidence=f["confidence"],
                zones_inside=f.get("zones_inside", []),
            )
            for f in d.get("frames", [])
        ]
        t.entry_crossings = [
            EntryCrossing(
                frame_idx=c["frame_idx"],
                pts_ms=c["pts_ms"],
                direction=c["direction"],
                zone_id=c["zone_id"],
            )
            for c in d.get("entry_crossings", [])
        ]
        t.zone_transitions = [
            ZoneTransition(
                zone_id=z["zone_id"],
                enter_frame=z["enter_frame"],
                enter_pts_ms=z["enter_pts_ms"],
                exit_frame=z.get("exit_frame"),
                exit_pts_ms=z.get("exit_pts_ms"),
            )
            for z in d.get("zone_transitions", [])
        ]
        return t


@dataclass
class RawEvent:
    """Event in the API-compatible format, ready for JSONL emission."""
    event_id: str
    store_id: str
    camera_id: str
    visitor_id: str
    event_type: str
    timestamp: datetime
    zone_id: Optional[str] = None
    dwell_ms: int = 0
    is_staff: bool = False
    confidence: float = 0.0
    metadata: Optional[dict] = None
    # Tracing fields (not emitted to API)
    tracklet_id: Optional[str] = None
    session_seq: int = 0

    def to_api_dict(self) -> dict:
        d = {
            "event_id": self.event_id,
            "store_id": self.store_id,
            "camera_id": self.camera_id,
            "visitor_id": self.visitor_id,
            "event_type": self.event_type,
            "timestamp": self.timestamp.isoformat(),
            "zone_id": self.zone_id,
            "dwell_ms": self.dwell_ms,
            "is_staff": self.is_staff,
            "confidence": round(self.confidence, 4),
            "metadata": self.metadata,
        }
        return d


@dataclass
class PersonIdentity:
    """Resolved person identity across cameras and re-entries."""
    person_id: str
    visitor_id: str
    embeddings: list[list[float]] = field(default_factory=list)
    is_staff: bool = False
    tracklet_ids: list[str] = field(default_factory=list)
    sessions: list[str] = field(default_factory=list)  # ordered visitor_ids for re-entries
    last_exit_pts_ms: Optional[float] = None
    last_exit_wall: Optional[datetime] = None

    @property
    def mean_embedding(self) -> Optional[list[float]]:
        if not self.embeddings:
            return None
        import numpy as np
        arr = np.array(self.embeddings)
        mean = arr.mean(axis=0)
        norm = np.linalg.norm(mean)
        if norm > 0:
            mean = mean / norm
        return mean.tolist()
