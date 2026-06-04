"""Pipeline configuration: camera config loader, default settings."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional


@dataclass
class ClipConfig:
    video_path: str
    store_id: str
    camera_id: str
    camera_type: str  # "entry", "zone", "billing"
    zones_covered: list[str]
    wall_clock_start: datetime

    @classmethod
    def from_dict(cls, d: dict) -> ClipConfig:
        return cls(
            video_path=d["video_path"],
            store_id=d["store_id"],
            camera_id=d["camera_id"],
            camera_type=d["camera_type"],
            zones_covered=d["zones_covered"],
            wall_clock_start=datetime.fromisoformat(
                d["wall_clock_start"].replace("Z", "+00:00")
            ),
        )


@dataclass
class PipelineConfig:
    clips: list[ClipConfig]
    pos_store_map: dict[str, str]
    stride: int = 2
    conf_threshold: float = 0.1
    cosine_threshold: float = 0.70
    reentry_window_min: float = 2.0   # minutes
    reentry_window_max: float = 60.0  # minutes
    device: str = "auto"
    output_dir: Path = field(default_factory=lambda: Path("data"))

    @classmethod
    def load(cls, config_path: str, **overrides) -> PipelineConfig:
        with open(config_path) as f:
            raw = json.load(f)

        clips = [ClipConfig.from_dict(c) for c in raw["clips"]]
        pos_store_map = raw.get("pos_store_map", {})

        cfg = cls(clips=clips, pos_store_map=pos_store_map)
        for k, v in overrides.items():
            if v is not None and hasattr(cfg, k):
                setattr(cfg, k, v)
        return cfg

    def clips_for_store(self, store_id: str) -> list[ClipConfig]:
        return [c for c in self.clips if c.store_id == store_id]

    @property
    def store_ids(self) -> list[str]:
        return list({c.store_id for c in self.clips})

    @property
    def tracklets_dir(self) -> Path:
        return self.output_dir / "tracklets"

    @property
    def events_dir(self) -> Path:
        return self.output_dir / "events_output"

    @property
    def frames_dir(self) -> Path:
        return self.output_dir / "reference_frames"

    def resolve_device(self) -> str:
        if self.device != "auto":
            return self.device
        try:
            import torch
            if torch.backends.mps.is_available():
                return "mps"
            if torch.cuda.is_available():
                return "cuda"
        except Exception:
            pass
        return "cpu"
