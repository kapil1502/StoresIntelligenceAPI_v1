from __future__ import annotations

from datetime import datetime, timezone, timedelta

from tests.conftest import make_event, seed_pos_transaction


def _seed_store_data(client, db_session):
    """Seed a store with visitors, zone visits, billing, and POS data."""
    now = datetime(2026, 3, 3, 14, 0, 0, tzinfo=timezone.utc)

    events = []
    # 5 customer visitors entering
    for i in range(5):
        ts = (now + timedelta(minutes=i * 10)).isoformat()
        events.append(make_event(f"E_ENTRY_{i}", visitor_id=f"VIS_{i:03d}", event_type="ENTRY", timestamp=ts))
        # Each visits a zone
        events.append(make_event(f"E_ZONE_{i}", visitor_id=f"VIS_{i:03d}", event_type="ZONE_ENTER",
                                 timestamp=(now + timedelta(minutes=i * 10 + 2)).isoformat(), zone_id="SKINCARE"))
        # Zone dwell
        events.append(make_event(f"E_DWELL_{i}", visitor_id=f"VIS_{i:03d}", event_type="ZONE_DWELL",
                                 timestamp=(now + timedelta(minutes=i * 10 + 3)).isoformat(),
                                 zone_id="SKINCARE", dwell_ms=5000 + i * 1000))

    # 3 visitors go to billing zone
    for i in range(3):
        billing_ts = (now + timedelta(minutes=i * 10 + 5)).isoformat()
        events.append(make_event(f"E_BILL_ENTER_{i}", visitor_id=f"VIS_{i:03d}", event_type="ZONE_ENTER",
                                 timestamp=billing_ts, zone_id="BILLING"))
        events.append(make_event(f"E_BILL_JOIN_{i}", visitor_id=f"VIS_{i:03d}", event_type="BILLING_QUEUE_JOIN",
                                 timestamp=(now + timedelta(minutes=i * 10 + 6)).isoformat(), zone_id="BILLING",
                                 metadata={"queue_depth": 2 + i}))

    # 1 visitor abandons billing queue
    events.append(make_event("E_ABANDON_0", visitor_id="VIS_002", event_type="BILLING_QUEUE_ABANDON",
                             timestamp=(now + timedelta(minutes=27)).isoformat(), zone_id="BILLING"))

    # 1 staff entry (should be excluded)
    events.append(make_event("E_STAFF_0", visitor_id="VIS_STAFF", event_type="ENTRY",
                             timestamp=now.isoformat(), is_staff=True))

    resp = client.post("/events/ingest", json={"events": events})
    assert resp.status_code == 200

    # POS transactions matching 2 of the 3 billing visitors
    seed_pos_transaction(db_session, "TXN_001", "STORE_BLR_002",
                         (now + timedelta(minutes=7)).isoformat())
    seed_pos_transaction(db_session, "TXN_002", "STORE_BLR_002",
                         (now + timedelta(minutes=17)).isoformat())


def test_metrics_normal(client, db_session):
    _seed_store_data(client, db_session)
    resp = client.get("/stores/STORE_BLR_002/metrics")
    assert resp.status_code == 200
    data = resp.json()

    assert data["store_id"] == "STORE_BLR_002"
    assert data["unique_visitors"] == 5
    assert data["conversion_rate"] > 0  # 2 converted out of 5
    assert "SKINCARE" in data["avg_dwell_per_zone"]
    assert data["queue_depth"] >= 0
    assert data["abandonment_rate"] > 0  # 1 out of 3
    assert data["data_confidence"] == "low"  # < 20 sessions


def test_metrics_staff_excluded(client, db_session):
    _seed_store_data(client, db_session)
    resp = client.get("/stores/STORE_BLR_002/metrics")
    data = resp.json()
    # Staff visitor should not be counted
    assert data["unique_visitors"] == 5  # Not 6


def test_metrics_zero_traffic(client):
    resp = client.get("/stores/STORE_EMPTY/metrics")
    assert resp.status_code == 200
    data = resp.json()
    assert data["unique_visitors"] == 0
    assert data["conversion_rate"] == 0.0
    assert data["avg_dwell_per_zone"] == {}
    assert data["queue_depth"] == 0
    assert data["abandonment_rate"] == 0.0
    assert data["data_confidence"] == "low"


def test_metrics_low_confidence_flag(client):
    # Fewer than 20 visitors
    events = [make_event(f"E_LC_{i}", visitor_id=f"VIS_{i}", event_type="ENTRY") for i in range(5)]
    client.post("/events/ingest", json={"events": events})
    resp = client.get("/stores/STORE_BLR_002/metrics")
    assert resp.json()["data_confidence"] == "low"


def test_metrics_high_confidence_flag(client):
    # 25 visitors — above threshold
    events = [make_event(f"E_HC_{i}", visitor_id=f"VIS_HC_{i}", event_type="ENTRY") for i in range(25)]
    client.post("/events/ingest", json={"events": events})
    resp = client.get("/stores/STORE_BLR_002/metrics")
    assert resp.json()["data_confidence"] == "high"
