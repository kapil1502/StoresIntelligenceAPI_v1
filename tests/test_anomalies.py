from __future__ import annotations

from datetime import datetime, timezone, timedelta

from tests.conftest import make_event


def test_anomalies_no_anomalies(client):
    """Store with no data should return empty anomalies list."""
    resp = client.get("/stores/STORE_EMPTY/anomalies")
    assert resp.status_code == 200
    data = resp.json()
    assert data["store_id"] == "STORE_EMPTY"
    assert data["anomalies"] == []


def test_anomalies_dead_zone(client):
    """Zone with no activity for >30 minutes should be flagged."""
    old_ts = (datetime.now(timezone.utc) - timedelta(minutes=45)).isoformat()
    events = [
        make_event("A_DZ_0", visitor_id="VIS_0", event_type="ZONE_ENTER",
                    timestamp=old_ts, zone_id="FRAGRANCES"),
    ]
    client.post("/events/ingest", json={"events": events})

    resp = client.get("/stores/STORE_BLR_002/anomalies")
    data = resp.json()
    dead_zones = [a for a in data["anomalies"] if a["type"] == "DEAD_ZONE"]
    assert len(dead_zones) >= 1
    assert dead_zones[0]["severity"] == "WARN"
    assert "suggested_action" in dead_zones[0]
    assert "FRAGRANCES" in dead_zones[0]["description"]


def test_anomalies_queue_spike(client):
    """Queue depth > 8 should trigger CRITICAL anomaly."""
    events = [
        make_event("A_QS_0", visitor_id="VIS_0", event_type="BILLING_QUEUE_JOIN",
                    zone_id="BILLING",
                    metadata={"queue_depth": 12}),
    ]
    client.post("/events/ingest", json={"events": events})

    resp = client.get("/stores/STORE_BLR_002/anomalies")
    data = resp.json()
    queue_spikes = [a for a in data["anomalies"] if a["type"] == "QUEUE_SPIKE"]
    assert len(queue_spikes) == 1
    assert queue_spikes[0]["severity"] == "CRITICAL"
    assert "12" in queue_spikes[0]["suggested_action"]


def test_anomalies_severity_levels(client):
    """Verify anomalies use valid severity levels."""
    old_ts = (datetime.now(timezone.utc) - timedelta(minutes=60)).isoformat()
    events = [
        make_event("A_SEV_0", visitor_id="VIS_0", event_type="ZONE_ENTER",
                    timestamp=old_ts, zone_id="MAKEUP"),
        make_event("A_SEV_1", visitor_id="VIS_1", event_type="BILLING_QUEUE_JOIN",
                    zone_id="BILLING", metadata={"queue_depth": 15}),
    ]
    client.post("/events/ingest", json={"events": events})

    resp = client.get("/stores/STORE_BLR_002/anomalies")
    for anomaly in resp.json()["anomalies"]:
        assert anomaly["severity"] in ("INFO", "WARN", "CRITICAL")
        assert anomaly["suggested_action"]
