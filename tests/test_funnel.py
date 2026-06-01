from __future__ import annotations

from datetime import datetime, timezone, timedelta

from tests.conftest import make_event, seed_pos_transaction


def test_funnel_normal(client, db_session):
    now = datetime(2026, 3, 3, 14, 0, 0, tzinfo=timezone.utc)
    events = []

    # 10 visitors enter
    for i in range(10):
        ts = (now + timedelta(minutes=i * 5)).isoformat()
        events.append(make_event(f"F_ENTRY_{i}", visitor_id=f"VIS_{i:03d}", event_type="ENTRY", timestamp=ts))

    # 7 visit a zone
    for i in range(7):
        events.append(make_event(f"F_ZONE_{i}", visitor_id=f"VIS_{i:03d}", event_type="ZONE_ENTER",
                                 timestamp=(now + timedelta(minutes=i * 5 + 2)).isoformat(), zone_id="SKINCARE"))

    # 4 join billing queue
    for i in range(4):
        billing_ts = (now + timedelta(minutes=i * 5 + 3)).isoformat()
        events.append(make_event(f"F_BILL_ENTER_{i}", visitor_id=f"VIS_{i:03d}", event_type="ZONE_ENTER",
                                 timestamp=billing_ts, zone_id="BILLING"))
        events.append(make_event(f"F_BILL_JOIN_{i}", visitor_id=f"VIS_{i:03d}", event_type="BILLING_QUEUE_JOIN",
                                 timestamp=(now + timedelta(minutes=i * 5 + 4)).isoformat(), zone_id="BILLING"))

    client.post("/events/ingest", json={"events": events})

    # 2 POS transactions within 5 min of billing presence
    seed_pos_transaction(db_session, "TXN_F_001", "STORE_BLR_002",
                         (now + timedelta(minutes=5)).isoformat())
    seed_pos_transaction(db_session, "TXN_F_002", "STORE_BLR_002",
                         (now + timedelta(minutes=10)).isoformat())

    resp = client.get("/stores/STORE_BLR_002/funnel")
    assert resp.status_code == 200
    data = resp.json()

    stages = {s["stage"]: s for s in data["stages"]}
    assert stages["Entry"]["count"] == 10
    assert stages["Zone Visit"]["count"] == 7
    assert stages["Billing Queue"]["count"] == 4
    assert stages["Purchase"]["count"] >= 1  # At least 1 converted

    # Drop-off percentages are calculated correctly
    assert stages["Entry"]["drop_off_pct"] == 0.0
    assert stages["Zone Visit"]["drop_off_pct"] == 30.0  # (10-7)/10 * 100


def test_funnel_reentry_dedup(client, db_session):
    now = datetime(2026, 3, 3, 14, 0, 0, tzinfo=timezone.utc)
    events = [
        make_event("F_RE_ENTRY", visitor_id="VIS_RE", event_type="ENTRY",
                    timestamp=now.isoformat()),
        make_event("F_RE_EXIT", visitor_id="VIS_RE", event_type="EXIT",
                    timestamp=(now + timedelta(minutes=10)).isoformat()),
        make_event("F_RE_REENTRY", visitor_id="VIS_RE", event_type="REENTRY",
                    timestamp=(now + timedelta(minutes=20)).isoformat()),
        make_event("F_RE_ZONE", visitor_id="VIS_RE", event_type="ZONE_ENTER",
                    timestamp=(now + timedelta(minutes=22)).isoformat(), zone_id="HAIRCARE"),
    ]
    client.post("/events/ingest", json={"events": events})

    resp = client.get("/stores/STORE_BLR_002/funnel")
    stages = {s["stage"]: s for s in resp.json()["stages"]}

    # Re-entry should NOT double-count — still 1 unique visitor
    assert stages["Entry"]["count"] == 1
    assert stages["Zone Visit"]["count"] == 1


def test_funnel_zero_traffic(client):
    resp = client.get("/stores/STORE_EMPTY/funnel")
    assert resp.status_code == 200
    stages = {s["stage"]: s for s in resp.json()["stages"]}
    assert all(s["count"] == 0 for s in stages.values())
    assert all(s["drop_off_pct"] == 0.0 for s in stages.values())


def test_funnel_staff_only(client):
    events = [
        make_event("F_STAFF_0", visitor_id="VIS_STAFF", event_type="ENTRY", is_staff=True),
        make_event("F_STAFF_1", visitor_id="VIS_STAFF", event_type="ZONE_ENTER",
                    zone_id="SKINCARE", is_staff=True),
    ]
    client.post("/events/ingest", json={"events": events})

    resp = client.get("/stores/STORE_BLR_002/funnel")
    stages = {s["stage"]: s for s in resp.json()["stages"]}
    assert stages["Entry"]["count"] == 0
    assert stages["Zone Visit"]["count"] == 0
