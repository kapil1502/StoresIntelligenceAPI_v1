"""
Seed script: generates realistic behavioral events and matching POS transactions
for STORE_BLR_002 and STORE_MUM_001, then POSTs events to the running API
and inserts POS data directly into the SQLite database.

Usage:
    python scripts/seed_data.py
"""

import csv
import random
import sqlite3
import uuid
from datetime import datetime, timezone, timedelta
from pathlib import Path

import httpx

API_BASE = "http://localhost:8000"
DB_PATH = "data/store_intelligence.db"

STORES = {
    "STORE_BLR_002": {
        "zones": ["SKINCARE", "HAIRCARE", "FRAGRANCES", "MAKEUP"],
        "cameras": {
            "ENTRANCE": "CAM_ENTRY_01",
            "SKINCARE": "CAM_ZONE_SKINCARE_01",
            "HAIRCARE": "CAM_ZONE_HAIRCARE_01",
            "FRAGRANCES": "CAM_ZONE_FRAGRANCES_01",
            "MAKEUP": "CAM_ZONE_MAKEUP_01",
            "BILLING": "CAM_BILLING_01",
        },
    },
    "STORE_MUM_001": {
        "zones": ["SKINCARE", "HAIRCARE", "MAKEUP"],
        "cameras": {
            "ENTRANCE": "CAM_ENTRY_01",
            "SKINCARE": "CAM_ZONE_SKINCARE_01",
            "HAIRCARE": "CAM_ZONE_HAIRCARE_01",
            "MAKEUP": "CAM_ZONE_MAKEUP_01",
            "BILLING": "CAM_BILLING_01",
        },
    },
}

random.seed(42)

# Collect POS transactions generated during visitor journeys
pos_transactions = []


def make_event(store_id, camera_id, visitor_id, event_type, ts, zone_id=None,
               dwell_ms=0, is_staff=False, metadata=None):
    return {
        "event_id": str(uuid.uuid4()),
        "store_id": store_id,
        "camera_id": camera_id,
        "visitor_id": visitor_id,
        "event_type": event_type,
        "timestamp": ts.isoformat(),
        "zone_id": zone_id,
        "dwell_ms": dwell_ms,
        "is_staff": is_staff,
        "confidence": round(random.uniform(0.75, 0.99), 2),
        "metadata": metadata,
    }


def generate_visitor_journey(store_id, visitor_id, entry_time, is_staff=False):
    """Simulate a full visitor journey through the store."""
    cfg = STORES[store_id]
    events = []
    t = entry_time

    # ENTRY
    events.append(make_event(
        store_id, cfg["cameras"]["ENTRANCE"], visitor_id,
        "ENTRY", t, is_staff=is_staff,
    ))
    t += timedelta(seconds=random.randint(10, 30))

    # Visit 1-3 random zones
    zones_to_visit = random.sample(cfg["zones"], k=random.randint(1, min(3, len(cfg["zones"]))))
    for zone in zones_to_visit:
        events.append(make_event(
            store_id, cfg["cameras"][zone], visitor_id,
            "ZONE_ENTER", t, zone_id=zone, is_staff=is_staff,
        ))
        t += timedelta(seconds=random.randint(20, 60))

        dwell = random.randint(3000, 45000)
        events.append(make_event(
            store_id, cfg["cameras"][zone], visitor_id,
            "ZONE_DWELL", t, zone_id=zone, dwell_ms=dwell, is_staff=is_staff,
            metadata={"sku_zone": zone, "session_seq": len(events)},
        ))
        t += timedelta(milliseconds=dwell)

        events.append(make_event(
            store_id, cfg["cameras"][zone], visitor_id,
            "ZONE_EXIT", t, zone_id=zone, is_staff=is_staff,
        ))
        t += timedelta(seconds=random.randint(5, 20))

    # Decide: go to billing or leave (60% chance for customers)
    goes_to_billing = random.random() < 0.6

    if goes_to_billing and not is_staff:
        events.append(make_event(
            store_id, cfg["cameras"]["BILLING"], visitor_id,
            "ZONE_ENTER", t, zone_id="BILLING",
        ))
        t += timedelta(seconds=random.randint(5, 15))

        queue_depth = random.randint(1, 6)
        events.append(make_event(
            store_id, cfg["cameras"]["BILLING"], visitor_id,
            "BILLING_QUEUE_JOIN", t, zone_id="BILLING",
            metadata={"queue_depth": queue_depth, "session_seq": len(events)},
        ))
        billing_zone_time = t  # Record when they were in billing zone
        t += timedelta(seconds=random.randint(30, 180))

        # 15% abandon
        abandons = random.random() < 0.15
        if abandons:
            events.append(make_event(
                store_id, cfg["cameras"]["BILLING"], visitor_id,
                "BILLING_QUEUE_ABANDON", t, zone_id="BILLING",
            ))
            t += timedelta(seconds=random.randint(10, 30))
        else:
            # Complete purchase — dwell in billing, then generate POS txn
            dwell = random.randint(30000, 120000)
            events.append(make_event(
                store_id, cfg["cameras"]["BILLING"], visitor_id,
                "ZONE_DWELL", t, zone_id="BILLING", dwell_ms=dwell,
            ))
            t += timedelta(milliseconds=dwell)

            # Generate a POS transaction within 5 minutes of billing zone presence
            pos_time = billing_zone_time + timedelta(seconds=random.randint(60, 280))
            pos_transactions.append({
                "transaction_id": f"TXN_{uuid.uuid4().hex[:8].upper()}",
                "store_id": store_id,
                "timestamp": pos_time.strftime("%Y-%m-%d %H:%M:%S"),
                "amount": round(random.uniform(199, 4999), 2),
            })

    # 5% re-enter
    if random.random() < 0.05 and not is_staff:
        events.append(make_event(
            store_id, cfg["cameras"]["ENTRANCE"], visitor_id, "EXIT", t,
        ))
        t += timedelta(minutes=random.randint(5, 20))
        events.append(make_event(
            store_id, cfg["cameras"]["ENTRANCE"], visitor_id, "REENTRY", t,
        ))
        t += timedelta(seconds=random.randint(30, 120))
        zone = random.choice(cfg["zones"])
        events.append(make_event(
            store_id, cfg["cameras"][zone], visitor_id,
            "ZONE_ENTER", t, zone_id=zone,
        ))
        t += timedelta(seconds=random.randint(30, 90))

    # EXIT
    events.append(make_event(
        store_id, cfg["cameras"]["ENTRANCE"], visitor_id, "EXIT", t, is_staff=is_staff,
    ))

    return events


def generate_all_events():
    all_events = []
    now = datetime.now(timezone.utc)

    for store_id in STORES:
        for i in range(30):
            visitor_id = f"VIS_{store_id[-3:]}_{i:03d}"
            entry_time = now - timedelta(minutes=random.randint(5, 120))
            events = generate_visitor_journey(store_id, visitor_id, entry_time)
            all_events.extend(events)

        for i in range(3):
            visitor_id = f"STAFF_{store_id[-3:]}_{i:03d}"
            entry_time = now - timedelta(minutes=random.randint(10, 100))
            events = generate_visitor_journey(store_id, visitor_id, entry_time, is_staff=True)
            all_events.extend(events)

    # Queue spike for anomaly testing
    spike_time = now - timedelta(minutes=2)
    all_events.append(make_event(
        "STORE_BLR_002", "CAM_BILLING_01", "VIS_002_SPIKE",
        "BILLING_QUEUE_JOIN", spike_time, zone_id="BILLING",
        metadata={"queue_depth": 12, "session_seq": 1},
    ))

    return all_events


def write_pos_csv():
    """Write generated POS transactions to the CSV file so the API loads them on startup."""
    if not pos_transactions:
        print("No POS transactions to write")
        return

    csv_path = Path("data/pos_transactions.csv")
    with open(csv_path, "w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=["transaction_id", "store_id", "timestamp", "amount", "visitor_id"])
        writer.writeheader()
        for txn in pos_transactions:
            writer.writerow({**txn, "visitor_id": ""})

    print(f"Wrote {len(pos_transactions)} POS transactions to {csv_path}")


def main():
    print("Generating events...")
    events = generate_all_events()
    print(f"Generated {len(events)} events and {len(pos_transactions)} POS transactions")

    # Write POS transactions to CSV (loaded by API on startup)
    write_pos_csv()

    # Send events via API in batches of 500
    batch_size = 500
    total_accepted = 0
    total_rejected = 0

    for i in range(0, len(events), batch_size):
        batch = events[i:i + batch_size]
        print(f"  Sending event batch {i // batch_size + 1} ({len(batch)} events)...")

        resp = httpx.post(f"{API_BASE}/events/ingest", json={"events": batch}, timeout=30)
        if resp.status_code == 200:
            data = resp.json()
            total_accepted += data["accepted"]
            total_rejected += data["rejected"]
            if data["failed"]:
                print(f"    Failed: {data['failed'][:3]}...")
        else:
            print(f"    ERROR: {resp.status_code} - {resp.text[:200]}")

    print(f"\nDone! Events accepted: {total_accepted}, rejected: {total_rejected}")
    print(f"POS transactions: {len(pos_transactions)}")
    print("\nTest endpoints:")
    print(f"  curl {API_BASE}/stores/STORE_BLR_002/metrics | python -m json.tool")
    print(f"  curl {API_BASE}/stores/STORE_BLR_002/funnel | python -m json.tool")
    print(f"  curl {API_BASE}/stores/STORE_BLR_002/heatmap | python -m json.tool")
    print(f"  curl {API_BASE}/stores/STORE_BLR_002/anomalies | python -m json.tool")
    print(f"  curl {API_BASE}/stores/STORE_MUM_001/metrics | python -m json.tool")
    print(f"  curl {API_BASE}/health | python -m json.tool")


if __name__ == "__main__":
    main()
