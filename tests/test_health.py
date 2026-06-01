from __future__ import annotations

from datetime import datetime, timezone, timedelta

from tests.conftest import make_event


def test_health_no_events(client):
    resp = client.get("/health")
    assert resp.status_code == 200
    data = resp.json()
    assert data["status"] == "healthy"
    assert data["uptime_seconds"] >= 0
    assert data["stores"] == []


def test_health_with_recent_events(client):
    now = datetime.now(timezone.utc)
    events = [
        make_event("H_001", store_id="STORE_BLR_002", event_type="ENTRY",
                    timestamp=now.isoformat()),
    ]
    client.post("/events/ingest", json={"events": events})

    resp = client.get("/health")
    data = resp.json()
    assert len(data["stores"]) >= 1

    blr = next(s for s in data["stores"] if s["store_id"] == "STORE_BLR_002")
    assert blr["last_event_timestamp"] is not None
    assert blr["stale_feed"] is False


def test_health_stale_feed(client):
    old_ts = (datetime.now(timezone.utc) - timedelta(minutes=15)).isoformat()
    events = [
        make_event("H_STALE_001", store_id="STORE_BLR_002", event_type="ENTRY",
                    timestamp=old_ts),
    ]
    client.post("/events/ingest", json={"events": events})

    resp = client.get("/health")
    data = resp.json()
    blr = next(s for s in data["stores"] if s["store_id"] == "STORE_BLR_002")
    assert blr["stale_feed"] is True


def test_health_multiple_stores(client):
    now = datetime.now(timezone.utc)
    events = [
        make_event("H_MS_001", store_id="STORE_BLR_002", event_type="ENTRY",
                    timestamp=now.isoformat()),
        make_event("H_MS_002", store_id="STORE_MUM_001", event_type="ENTRY",
                    visitor_id="VIS_M001", timestamp=now.isoformat()),
    ]
    client.post("/events/ingest", json={"events": events})

    resp = client.get("/health")
    data = resp.json()
    store_ids = {s["store_id"] for s in data["stores"]}
    assert "STORE_BLR_002" in store_ids
    assert "STORE_MUM_001" in store_ids
