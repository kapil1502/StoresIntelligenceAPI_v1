from __future__ import annotations

from datetime import datetime, timezone, timedelta

from tests.conftest import make_event


def test_heatmap_normal(client):
    now = datetime(2026, 3, 3, 14, 0, 0, tzinfo=timezone.utc)
    events = []

    # Multiple zone visits with dwell
    for i in range(5):
        events.append(make_event(f"H_ZE_SK_{i}", visitor_id=f"VIS_{i}", event_type="ZONE_ENTER",
                                 timestamp=(now + timedelta(minutes=i)).isoformat(), zone_id="SKINCARE"))
        events.append(make_event(f"H_ZD_SK_{i}", visitor_id=f"VIS_{i}", event_type="ZONE_DWELL",
                                 timestamp=(now + timedelta(minutes=i, seconds=30)).isoformat(),
                                 zone_id="SKINCARE", dwell_ms=5000))

    for i in range(2):
        events.append(make_event(f"H_ZE_HC_{i}", visitor_id=f"VIS_{i}", event_type="ZONE_ENTER",
                                 timestamp=(now + timedelta(minutes=i + 10)).isoformat(), zone_id="HAIRCARE"))

    # Need ENTRY events for visitors to exist
    for i in range(5):
        events.append(make_event(f"H_ENTRY_{i}", visitor_id=f"VIS_{i}", event_type="ENTRY",
                                 timestamp=(now - timedelta(minutes=1)).isoformat()))

    client.post("/events/ingest", json={"events": events})

    resp = client.get("/stores/STORE_BLR_002/heatmap")
    assert resp.status_code == 200
    data = resp.json()

    zones = {z["zone_id"]: z for z in data["zones"]}
    assert "SKINCARE" in zones
    assert "HAIRCARE" in zones

    # SKINCARE has more visits, should have score 100
    assert zones["SKINCARE"]["normalized_score"] == 100
    assert zones["HAIRCARE"]["normalized_score"] < 100
    assert zones["SKINCARE"]["avg_dwell_ms"] > 0


def test_heatmap_empty(client):
    resp = client.get("/stores/STORE_EMPTY/heatmap")
    assert resp.status_code == 200
    assert resp.json()["zones"] == []


def test_heatmap_single_zone(client):
    events = [
        make_event("H_SINGLE_0", visitor_id="VIS_0", event_type="ZONE_ENTER",
                    zone_id="MAKEUP", dwell_ms=3000),
    ]
    client.post("/events/ingest", json={"events": events})

    resp = client.get("/stores/STORE_BLR_002/heatmap")
    zones = resp.json()["zones"]
    assert len(zones) == 1
    assert zones[0]["normalized_score"] == 100


def test_heatmap_staff_excluded(client):
    events = [
        make_event("H_STAFF_0", visitor_id="VIS_STAFF", event_type="ZONE_ENTER",
                    zone_id="SKINCARE", is_staff=True),
    ]
    client.post("/events/ingest", json={"events": events})

    resp = client.get("/stores/STORE_BLR_002/heatmap")
    # Staff events should not appear
    assert resp.json()["zones"] == []
