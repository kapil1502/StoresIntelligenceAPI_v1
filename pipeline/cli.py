"""CLI entry point for the detection pipeline."""

from __future__ import annotations

import json
import logging
import sys
from pathlib import Path
from typing import Optional

import typer

app = typer.Typer(
    name="pipeline",
    help="Computer vision detection pipeline for Store Intelligence API.",
)


def _setup_logging(verbose: bool = False):
    level = logging.DEBUG if verbose else logging.INFO
    logging.basicConfig(
        level=level,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
        datefmt="%H:%M:%S",
        stream=sys.stderr,
    )


@app.command()
def run(
    config: str = typer.Option("data/camera_config.json", help="Path to camera_config.json"),
    stride: int = typer.Option(2, help="Frame stride (process every Nth frame)"),
    device: str = typer.Option("auto", help="Device: auto, cpu, mps, cuda"),
    cosine_threshold: float = typer.Option(0.70, help="Cosine similarity threshold for Re-ID"),
    pos_csv: str = typer.Option("data/POS - sample transactions.csv", help="Path to POS CSV"),
    post_to_api: bool = typer.Option(False, help="POST events to running API after pipeline"),
    api_url: str = typer.Option("http://localhost:8000", help="API base URL"),
    verbose: bool = typer.Option(False, "--verbose", "-v", help="Debug logging"),
):
    """Run the full 3-pass pipeline: detect -> resolve -> correlate."""
    _setup_logging(verbose)
    logger = logging.getLogger("pipeline")

    from pipeline.config import PipelineConfig
    from pipeline.emitter import ingest_events_to_api, write_events_jsonl
    from pipeline.pass1_detect import run_pass1
    from pipeline.pass2_resolve import run_pass2
    from pipeline.pass3_correlate import run_pass3

    cfg = PipelineConfig.load(
        config,
        stride=stride,
        device=device,
        cosine_threshold=cosine_threshold,
    )

    logger.info("=" * 60)
    logger.info("Detection Pipeline")
    logger.info(f"  Config: {config}")
    logger.info(f"  Clips: {len(cfg.clips)}")
    logger.info(f"  Stores: {cfg.store_ids}")
    logger.info(f"  Stride: {cfg.stride}, Device: {cfg.resolve_device()}")
    logger.info(f"  Cosine threshold: {cfg.cosine_threshold}")
    logger.info("=" * 60)

    # Pass 1: Detection & Tracking
    run_pass1(cfg)

    # Pass 2: Identity Resolution
    store_events = run_pass2(cfg)

    # Pass 3: POS Correlation
    store_events = run_pass3(store_events, cfg, pos_csv)

    # Write events to JSONL
    for store_id, events in store_events.items():
        write_events_jsonl(events, cfg.events_dir, store_id)

    # Optionally POST to API
    if post_to_api:
        ingest_events_to_api(cfg.events_dir, api_url)

    logger.info("Pipeline complete!")


@app.command()
def pass1(
    config: str = typer.Option("data/camera_config.json", help="Path to camera_config.json"),
    video: Optional[str] = typer.Option(None, help="Process single video (path)"),
    stride: int = typer.Option(2, help="Frame stride"),
    device: str = typer.Option("auto", help="Device: auto, cpu, mps, cuda"),
    verbose: bool = typer.Option(False, "--verbose", "-v"),
):
    """Run Pass 1 only: detection and tracking."""
    _setup_logging(verbose)
    logger = logging.getLogger("pipeline")

    from pipeline.config import PipelineConfig
    from pipeline.pass1_detect import process_clip, save_tracklets

    cfg = PipelineConfig.load(config, stride=stride, device=device)

    if video:
        # Find the clip config for this video
        clip = None
        for c in cfg.clips:
            if c.video_path == video or Path(c.video_path).resolve() == Path(video).resolve():
                clip = c
                break
        if clip is None:
            logger.error(f"Video not found in config: {video}")
            raise typer.Exit(1)

        tracklets = process_clip(clip, cfg)
        save_tracklets(tracklets, cfg.tracklets_dir, clip.store_id, clip.camera_id)
    else:
        from pipeline.pass1_detect import run_pass1
        run_pass1(cfg)


@app.command()
def pass2(
    config: str = typer.Option("data/camera_config.json", help="Path to camera_config.json"),
    store: Optional[str] = typer.Option(None, help="Process single store"),
    cosine_threshold: float = typer.Option(0.70, help="Cosine similarity threshold"),
    verbose: bool = typer.Option(False, "--verbose", "-v"),
):
    """Run Pass 2 only: identity resolution."""
    _setup_logging(verbose)
    logger = logging.getLogger("pipeline")

    from pipeline.config import PipelineConfig
    from pipeline.emitter import write_events_jsonl
    from pipeline.pass2_resolve import resolve_identities

    cfg = PipelineConfig.load(config, cosine_threshold=cosine_threshold)

    stores = [store] if store else cfg.store_ids
    for sid in stores:
        events = resolve_identities(sid, cfg)
        write_events_jsonl(events, cfg.events_dir, sid)


@app.command()
def pass3(
    config: str = typer.Option("data/camera_config.json", help="Path to camera_config.json"),
    store: Optional[str] = typer.Option(None, help="Process single store"),
    pos: str = typer.Option("data/POS - sample transactions.csv", help="POS CSV path"),
    verbose: bool = typer.Option(False, "--verbose", "-v"),
):
    """Run Pass 3 only: POS correlation."""
    _setup_logging(verbose)
    logger = logging.getLogger("pipeline")

    import json as json_mod
    from pipeline.config import PipelineConfig
    from pipeline.emitter import write_events_jsonl
    from pipeline.pass3_correlate import correlate_pos
    from pipeline.schemas import RawEvent

    cfg = PipelineConfig.load(config)
    stores = [store] if store else cfg.store_ids

    for sid in stores:
        # Load existing events from JSONL
        events_path = cfg.events_dir / f"{sid}_events.jsonl"
        if not events_path.exists():
            logger.warning(f"No events file for {sid}, run pass2 first")
            continue

        events = []
        with open(events_path) as f:
            for line in f:
                d = json_mod.loads(line.strip())
                from datetime import datetime
                events.append(RawEvent(
                    event_id=d["event_id"],
                    store_id=d["store_id"],
                    camera_id=d["camera_id"],
                    visitor_id=d["visitor_id"],
                    event_type=d["event_type"],
                    timestamp=datetime.fromisoformat(d["timestamp"]),
                    zone_id=d.get("zone_id"),
                    dwell_ms=d.get("dwell_ms", 0),
                    is_staff=d.get("is_staff", False),
                    confidence=d.get("confidence", 0.0),
                    metadata=d.get("metadata"),
                ))

        updated = correlate_pos(sid, events, cfg, pos)
        write_events_jsonl(updated, cfg.events_dir, sid)


@app.command(name="extract-frames")
def extract_frames(
    config: str = typer.Option("data/camera_config.json", help="Path to camera_config.json"),
    output: str = typer.Option("data/reference_frames", help="Output directory"),
):
    """Extract reference frames from each video clip."""
    _setup_logging()
    logger = logging.getLogger("pipeline")

    import cv2
    from pipeline.config import PipelineConfig

    cfg = PipelineConfig.load(config)
    out_dir = Path(output)
    out_dir.mkdir(parents=True, exist_ok=True)

    for clip in cfg.clips:
        cap = cv2.VideoCapture(clip.video_path)
        if not cap.isOpened():
            logger.error(f"Failed to open: {clip.video_path}")
            continue

        total = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
        target = min(100, total // 2)
        cap.set(cv2.CAP_PROP_POS_FRAMES, target)
        ret, frame = cap.read()

        if ret:
            out_path = out_dir / f"{clip.store_id}_{clip.camera_id}.png"
            cv2.imwrite(str(out_path), frame)
            w = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH))
            h = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
            logger.info(f"Saved {out_path.name} ({w}x{h})")
        else:
            logger.error(f"Failed to read frame from: {clip.video_path}")

        cap.release()


@app.command()
def ingest(
    events_dir: str = typer.Option("data/events_output", help="Directory with JSONL event files"),
    api_url: str = typer.Option("http://localhost:8000", help="API base URL"),
    verbose: bool = typer.Option(False, "--verbose", "-v"),
):
    """Ingest JSONL events into the running API."""
    _setup_logging(verbose)

    from pipeline.emitter import ingest_events_to_api
    ingest_events_to_api(Path(events_dir), api_url)


if __name__ == "__main__":
    app()
