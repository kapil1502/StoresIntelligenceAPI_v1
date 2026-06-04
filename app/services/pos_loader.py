from __future__ import annotations

import csv
import logging
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

from sqlalchemy import text
from sqlalchemy.engine import Engine

logger = logging.getLogger("store_intelligence")


def _resolve_csv_path(primary: str, fallback: str) -> Optional[Path]:
    p = Path(primary)
    if p.exists():
        return p
    f = Path(fallback)
    if f.exists():
        logger.info(f"Primary POS CSV not found at {primary}, using fallback {fallback}")
        return f
    return None


def _load_standard_format(path: Path) -> list[dict]:
    """Load the standard pos_transactions.csv format."""
    rows = []
    with open(path, newline="") as f:
        reader = csv.DictReader(f)
        for row in reader:
            rows.append({
                "transaction_id": row["transaction_id"],
                "store_id": row["store_id"],
                "timestamp": datetime.fromisoformat(
                    row["timestamp"].replace("Z", "+00:00")
                ),
                "amount": float(row["amount"]),
                "visitor_id": row.get("visitor_id") or None,
            })
    return rows


def _load_sample_format(path: Path, store_map: dict) -> list[dict]:
    """Load the POS sample transactions CSV and convert to standard format.

    The sample CSV has columns: order_id, order_date, order_time, store_id,
    product_id, brand_name, total_amount. Multiple rows can share the same
    order_date+order_time (product line items in the same transaction).
    We aggregate by (order_date, order_time, store_id) into single transactions.
    """
    # Aggregate line items by (date, time, store) into transactions
    txn_map: dict[tuple, float] = defaultdict(float)
    with open(path, newline="") as f:
        reader = csv.DictReader(f)
        for row in reader:
            key = (row["order_date"], row["order_time"], row["store_id"])
            txn_map[key] += float(row["total_amount"])

    rows = []
    for (date_str, time_str, raw_store_id), total in txn_map.items():
        mapped_store = store_map.get(raw_store_id, raw_store_id)
        # Parse DD-MM-YYYY + HH:MM:SS into ISO datetime
        dt = datetime.strptime(f"{date_str} {time_str}", "%d-%m-%Y %H:%M:%S")
        dt = dt.replace(tzinfo=timezone.utc)
        txn_id = f"TXN_{date_str}_{time_str}_{raw_store_id}".replace(" ", "_")
        rows.append({
            "transaction_id": txn_id,
            "store_id": mapped_store,
            "timestamp": dt,
            "amount": round(total, 2),
            "visitor_id": None,
        })
    return rows


def load_pos_data(
    engine: Engine,
    csv_path: str,
    force_reload: bool = False,
    fallback_path: str = "",
    store_map: Optional[dict] = None,
) -> None:
    path = _resolve_csv_path(csv_path, fallback_path)
    if path is None:
        logger.warning(f"POS CSV not found at {csv_path} or fallback, skipping load")
        return

    with engine.connect() as conn:
        if force_reload:
            conn.execute(text("DELETE FROM pos_transactions"))
            conn.commit()
            logger.info("Cleared existing POS data for reload")
        else:
            existing = conn.execute(text("SELECT COUNT(*) FROM pos_transactions")).scalar()
            if existing and existing > 0:
                logger.info(f"POS data already loaded ({existing} rows), skipping")
                return

        # Detect format by header
        with open(path, newline="") as f:
            header = csv.DictReader(f).fieldnames or []

        if "transaction_id" in header:
            rows = _load_standard_format(path)
        elif "order_id" in header:
            rows = _load_sample_format(path, store_map or {})
        else:
            logger.error(f"Unrecognized POS CSV format in {path}: {header}")
            return

        if rows:
            conn.execute(
                text(
                    "INSERT OR IGNORE INTO pos_transactions "
                    "(transaction_id, store_id, timestamp, amount, visitor_id) "
                    "VALUES (:transaction_id, :store_id, :timestamp, :amount, :visitor_id)"
                ),
                rows,
            )
            conn.commit()
            logger.info(f"Loaded {len(rows)} POS transactions from {path}")
