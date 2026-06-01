import csv
import logging
from datetime import datetime, timezone
from pathlib import Path

from sqlalchemy import text
from sqlalchemy.engine import Engine

logger = logging.getLogger("store_intelligence")


def load_pos_data(engine: Engine, csv_path: str, force_reload: bool = False) -> None:
    path = Path(csv_path)
    if not path.exists():
        logger.warning(f"POS CSV not found at {csv_path}, skipping load")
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

        with open(path, newline="") as f:
            reader = csv.DictReader(f)
            rows = []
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
                logger.info(f"Loaded {len(rows)} POS transactions from {csv_path}")
