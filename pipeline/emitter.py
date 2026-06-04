"""Event emitter: write events to JSONL and optionally POST to the API."""

from __future__ import annotations

import json
import logging
from pathlib import Path

from pipeline.schemas import RawEvent

logger = logging.getLogger(__name__)


def write_events_jsonl(
    events: list[RawEvent],
    output_dir: Path,
    store_id: str,
) -> Path:
    """Write events to a JSONL file (one JSON object per line).

    Each line conforms to the app.schemas.EventIn Pydantic model.
    """
    output_dir.mkdir(parents=True, exist_ok=True)
    path = output_dir / f"{store_id}_events.jsonl"

    with open(path, "w") as f:
        for evt in events:
            f.write(json.dumps(evt.to_api_dict()) + "\n")

    logger.info(f"Wrote {len(events)} events to {path}")
    return path


def ingest_events_to_api(
    events_dir: Path,
    api_url: str = "http://localhost:8000",
    batch_size: int = 500,
):
    """Read JSONL event files and POST them to the running API.

    Same pattern as scripts/seed_data.py.
    """
    import httpx

    jsonl_files = sorted(events_dir.glob("*_events.jsonl"))
    if not jsonl_files:
        logger.warning(f"No event files found in {events_dir}")
        return

    total_accepted = 0
    total_rejected = 0

    for jsonl_path in jsonl_files:
        logger.info(f"Ingesting {jsonl_path.name}...")

        events = []
        with open(jsonl_path) as f:
            for line in f:
                line = line.strip()
                if line:
                    events.append(json.loads(line))

        # POST in batches
        for i in range(0, len(events), batch_size):
            batch = events[i:i + batch_size]
            batch_num = i // batch_size + 1

            try:
                resp = httpx.post(
                    f"{api_url}/events/ingest",
                    json={"events": batch},
                    timeout=30,
                )
                if resp.status_code == 200:
                    data = resp.json()
                    total_accepted += data["accepted"]
                    total_rejected += data["rejected"]
                    if data["failed"]:
                        logger.warning(f"  Batch {batch_num}: {len(data['failed'])} failures")
                        for fail in data["failed"][:3]:
                            logger.warning(f"    idx={fail['index']}: {fail['error']}")
                else:
                    logger.error(f"  Batch {batch_num}: HTTP {resp.status_code} - {resp.text[:200]}")
            except Exception as e:
                logger.error(f"  Batch {batch_num}: {e}")

    logger.info(f"Ingestion complete: accepted={total_accepted}, rejected={total_rejected}")
