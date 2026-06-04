"""Pass 3: POS correlation and abandonment reclassification.

Events + POS transactions -> reclassify billing visitors without a purchase as BILLING_QUEUE_ABANDON.
"""

from __future__ import annotations

import csv
import logging
from collections import defaultdict
from datetime import datetime, timedelta
from pathlib import Path

from pipeline.config import PipelineConfig
from pipeline.schemas import RawEvent
from pipeline.utils import deterministic_event_id

logger = logging.getLogger(__name__)

# A billing zone visit within this window before a POS transaction = purchase
POS_CORRELATION_WINDOW_MINUTES = 5


def _load_pos_transactions(
    csv_path: str,
    pos_store_map: dict[str, str],
) -> dict[str, list[datetime]]:
    """Load POS transactions and group by mapped store_id.

    Returns: {store_id: [transaction_datetimes]}
    """
    transactions: dict[str, list[datetime]] = defaultdict(list)
    path = Path(csv_path)

    if not path.exists():
        logger.warning(f"POS CSV not found: {csv_path}")
        return transactions

    with open(path, newline="") as f:
        reader = csv.DictReader(f)
        for row in reader:
            raw_store = row.get("store_id", "").strip()
            mapped_store = pos_store_map.get(raw_store, raw_store)

            # Parse date + time
            date_str = row.get("order_date", "").strip()
            time_str = row.get("order_time", "").strip()

            if not date_str or not time_str:
                continue

            try:
                # Handle DD-MM-YYYY format
                dt = datetime.strptime(f"{date_str} {time_str}", "%d-%m-%Y %H:%M:%S")
            except ValueError:
                try:
                    dt = datetime.strptime(f"{date_str} {time_str}", "%Y-%m-%d %H:%M:%S")
                except ValueError:
                    continue

            transactions[mapped_store].append(dt)

    for store_id in transactions:
        transactions[store_id].sort()

    total = sum(len(v) for v in transactions.values())
    logger.info(f"Loaded {total} POS transactions across {len(transactions)} stores")
    return transactions


def correlate_pos(
    store_id: str,
    events: list[RawEvent],
    config: PipelineConfig,
    pos_csv_path: str = "data/POS - sample transactions.csv",
) -> list[RawEvent]:
    """Run Pass 3: correlate billing events with POS transactions.

    For each visitor who joined the billing queue but has no BILLING_QUEUE_ABANDON:
    - If a POS transaction exists within 5 minutes after their billing zone entry -> confirmed purchase
    - If no POS match -> insert BILLING_QUEUE_ABANDON event
    """
    logger.info(f"=== Pass 3: POS Correlation for {store_id} ===")

    pos_data = _load_pos_transactions(pos_csv_path, config.pos_store_map)
    store_transactions = pos_data.get(store_id, [])

    if not store_transactions:
        logger.warning(f"No POS transactions for {store_id}, skipping correlation")
        return events

    # Group events by visitor
    visitor_events: dict[str, list[RawEvent]] = defaultdict(list)
    for evt in events:
        visitor_events[evt.visitor_id].append(evt)

    # Find billing queue joins without explicit abandonment
    new_events: list[RawEvent] = list(events)
    abandon_count = 0

    for visitor_id, v_events in visitor_events.items():
        billing_joins = [e for e in v_events if e.event_type == "BILLING_QUEUE_JOIN"]
        has_abandon = any(e.event_type == "BILLING_QUEUE_ABANDON" for e in v_events)

        if not billing_joins or has_abandon:
            continue

        for join_evt in billing_joins:
            billing_time = join_evt.timestamp

            # Check for POS transaction within 5 minutes after billing zone entry
            has_purchase = False
            window_start = billing_time
            window_end = billing_time + timedelta(minutes=POS_CORRELATION_WINDOW_MINUTES)

            for txn_time in store_transactions:
                # Make naive for comparison if needed
                bt = billing_time.replace(tzinfo=None) if billing_time.tzinfo else billing_time
                tt = txn_time.replace(tzinfo=None) if txn_time.tzinfo else txn_time
                we = window_end.replace(tzinfo=None) if window_end.tzinfo else window_end

                if bt <= tt <= we:
                    has_purchase = True
                    break

            if not has_purchase:
                # No POS match -> insert BILLING_QUEUE_ABANDON
                abandon_time = billing_time + timedelta(seconds=120)  # Estimate 2 min after join
                abandon_event = RawEvent(
                    event_id=deterministic_event_id(
                        join_evt.store_id, join_evt.camera_id,
                        join_evt.tracklet_id or "unknown",
                        "BILLING_QUEUE_ABANDON", 0,
                    ),
                    store_id=join_evt.store_id,
                    camera_id=join_evt.camera_id,
                    visitor_id=visitor_id,
                    event_type="BILLING_QUEUE_ABANDON",
                    timestamp=abandon_time,
                    zone_id="BILLING",
                    is_staff=join_evt.is_staff,
                    confidence=join_evt.confidence,
                    tracklet_id=join_evt.tracklet_id,
                )
                new_events.append(abandon_event)
                abandon_count += 1

    # Re-sort by timestamp
    new_events.sort(key=lambda e: e.timestamp)

    logger.info(f"  Added {abandon_count} BILLING_QUEUE_ABANDON events")
    logger.info(f"  Total events: {len(new_events)}")
    logger.info(f"=== Pass 3 Complete for {store_id} ===")

    return new_events


def run_pass3(
    store_events: dict[str, list[RawEvent]],
    config: PipelineConfig,
    pos_csv_path: str = "data/POS - sample transactions.csv",
) -> dict[str, list[RawEvent]]:
    """Run Pass 3 for all stores."""
    logger.info(f"=== Pass 3: POS Correlation ({len(store_events)} stores) ===")

    results = {}
    for store_id, events in store_events.items():
        results[store_id] = correlate_pos(store_id, events, config, pos_csv_path)

    return results
