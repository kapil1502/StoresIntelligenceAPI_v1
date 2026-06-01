from __future__ import annotations

from datetime import datetime, timezone, timedelta

from tests.conftest import make_event, seed_pos_transaction


def test_empty_store_all_endpoints(client):
    """A store with zero events should return valid responses across all endpoints."""
    store = "STORE_NONEXISTENT"

    # Metrics
    resp = client.get(f"/stores/{store}/metrics")
    assert resp.status_code == 200
    data = resp.json()
    assert data["unique_visitors"] == 0
    assert data["conversion_rate"] == 0.0
    assert data["queue_depth"] == 0
    assert data["abandonment_rate"] == 0.0

    # Funnel
    resp = client.get(f"/stores/{store}/funnel")
    assert resp.status_code == 200
    assert all(s["count"] == 0 for s in resp.json()["stages"])

    # Heatmap
    resp = client.get(f"/stores/{store}/heatmap")
    assert resp.status_code == 200
    assert resp.json()["zones"] == []

    # Anomalies
    resp = client.get(f"/stores/{store}/anomalies")
    assert resp.status_code == 200
    assert resp.json()["anomalies"] == []


def test_staff_only_store(client):
    """A store with only staff events should show zero customer analytics."""
    events = [
        make_event("EDGE_STAFF_0", visitor_id="STAFF_001", event_type="ENTRY", is_staff=True),
        make_event("EDGE_STAFF_1", visitor_id="STAFF_001", event_type="ZONE_ENTER",
                    zone_id="SKINCARE", is_staff=True),
        make_event("EDGE_STAFF_2", visitor_id="STAFF_001", event_type="ZONE_DWELL",
                    zone_id="SKINCARE", dwell_ms=30000, is_staff=True),
        make_event("EDGE_STAFF_3", visitor_id="STAFF_002", event_type="ENTRY", is_staff=True),
    ]
    client.post("/events/ingest", json={"events": events})

    resp = client.get("/stores/STORE_BLR_002/metrics")
    data = resp.json()
    assert data["unique_visitors"] == 0
    assert data["conversion_rate"] == 0.0
    assert data["abandonment_rate"] == 0.0

    resp = client.get("/stores/STORE_BLR_002/funnel")
    assert all(s["count"] == 0 for s in resp.json()["stages"])


def test_zero_purchases_store(client, db_session):
    """Store with visitors but no POS transactions should have 0 conversion."""
    now = datetime(2026, 3, 3, 14, 0, 0, tzinfo=timezone.utc)
    events = [
        make_event("EDGE_NP_0", visitor_id="VIS_NP_0", event_type="ENTRY",
                    timestamp=now.isoformat()),
        make_event("EDGE_NP_1", visitor_id="VIS_NP_0", event_type="ZONE_ENTER",
                    timestamp=(now + timedelta(minutes=2)).isoformat(), zone_id="BILLING"),
        make_event("EDGE_NP_2", visitor_id="VIS_NP_0", event_type="BILLING_QUEUE_JOIN",
                    timestamp=(now + timedelta(minutes=3)).isoformat(), zone_id="BILLING"),
    ]
    client.post("/events/ingest", json={"events": events})
    # No POS transactions seeded

    resp = client.get("/stores/STORE_BLR_002/metrics")
    data = resp.json()
    assert data["conversion_rate"] == 0.0


def test_reentry_session_handling(client, db_session):
    """Re-entry should not inflate visitor counts or funnel numbers."""
    now = datetime(2026, 3, 3, 14, 0, 0, tzinfo=timezone.utc)
    events = [
        make_event("EDGE_RE_0", visitor_id="VIS_RE", event_type="ENTRY",
                    timestamp=now.isoformat()),
        make_event("EDGE_RE_1", visitor_id="VIS_RE", event_type="EXIT",
                    timestamp=(now + timedelta(minutes=15)).isoformat()),
        make_event("EDGE_RE_2", visitor_id="VIS_RE", event_type="REENTRY",
                    timestamp=(now + timedelta(minutes=30)).isoformat()),
        make_event("EDGE_RE_3", visitor_id="VIS_RE", event_type="ZONE_ENTER",
                    timestamp=(now + timedelta(minutes=32)).isoformat(), zone_id="SKINCARE"),
        make_event("EDGE_RE_4", visitor_id="VIS_RE", event_type="ZONE_ENTER",
                    timestamp=(now + timedelta(minutes=35)).isoformat(), zone_id="BILLING"),
        make_event("EDGE_RE_5", visitor_id="VIS_RE", event_type="BILLING_QUEUE_JOIN",
                    timestamp=(now + timedelta(minutes=36)).isoformat(), zone_id="BILLING"),
    ]
    client.post("/events/ingest", json={"events": events})

    # Seed POS
    seed_pos_transaction(db_session, "TXN_RE", "STORE_BLR_002",
                         (now + timedelta(minutes=38)).isoformat())

    # Metrics: should count as 1 unique visitor
    resp = client.get("/stores/STORE_BLR_002/metrics")
    assert resp.json()["unique_visitors"] == 1

    # Funnel: should count as 1 at each stage
    resp = client.get("/stores/STORE_BLR_002/funnel")
    stages = {s["stage"]: s for s in resp.json()["stages"]}
    assert stages["Entry"]["count"] == 1
    assert stages["Zone Visit"]["count"] == 1
    assert stages["Billing Queue"]["count"] == 1
    assert stages["Purchase"]["count"] == 1
