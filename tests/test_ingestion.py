from __future__ import annotations

from tests.conftest import make_event


def test_ingest_valid_batch(client):
    events = [make_event(f"EVT_{i:03d}") for i in range(5)]
    resp = client.post("/events/ingest", json={"events": events})
    assert resp.status_code == 200
    data = resp.json()
    assert data["accepted"] == 5
    assert data["rejected"] == 0
    assert data["failed"] == []


def test_ingest_duplicate_idempotent(client):
    evt = make_event("EVT_DUP_001")
    resp1 = client.post("/events/ingest", json={"events": [evt]})
    assert resp1.json()["accepted"] == 1

    # Second call with same event_id — should still succeed (idempotent)
    resp2 = client.post("/events/ingest", json={"events": [evt]})
    assert resp2.status_code == 200
    # INSERT OR IGNORE means it's silently ignored, still counted as accepted
    assert resp2.json()["accepted"] == 1


def test_ingest_partial_failure(client):
    events = [
        make_event("EVT_GOOD_001"),
        {"event_id": "EVT_BAD_001", "store_id": "X"},  # Missing required fields
        make_event("EVT_GOOD_002"),
    ]
    resp = client.post("/events/ingest", json={"events": events})
    # Pydantic validation at the request level will reject the whole batch
    # because IngestRequest validates all events together
    assert resp.status_code == 422


def test_ingest_invalid_event_type(client):
    evt = make_event("EVT_BAD_TYPE")
    evt["event_type"] = "INVALID_TYPE"
    resp = client.post("/events/ingest", json={"events": [evt]})
    assert resp.status_code == 422


def test_ingest_empty_batch(client):
    resp = client.post("/events/ingest", json={"events": []})
    assert resp.status_code == 200
    data = resp.json()
    assert data["accepted"] == 0
    assert data["rejected"] == 0


def test_ingest_over_500_events(client):
    events = [make_event(f"EVT_{i:04d}") for i in range(501)]
    resp = client.post("/events/ingest", json={"events": events})
    assert resp.status_code == 422


def test_ingest_confidence_bounds(client):
    # confidence too high
    evt = make_event("EVT_CONF_HIGH")
    evt["confidence"] = 1.5
    resp = client.post("/events/ingest", json={"events": [evt]})
    assert resp.status_code == 422

    # confidence too low
    evt2 = make_event("EVT_CONF_LOW")
    evt2["confidence"] = -0.1
    resp2 = client.post("/events/ingest", json={"events": [evt2]})
    assert resp2.status_code == 422


def test_ingest_all_event_types(client):
    types = [
        "ENTRY", "EXIT", "ZONE_ENTER", "ZONE_EXIT", "ZONE_DWELL",
        "BILLING_QUEUE_JOIN", "BILLING_QUEUE_ABANDON", "REENTRY",
    ]
    events = [make_event(f"EVT_TYPE_{i}", event_type=t, zone_id="SKINCARE" if "ZONE" in t else None)
              for i, t in enumerate(types)]
    resp = client.post("/events/ingest", json={"events": events})
    assert resp.status_code == 200
    assert resp.json()["accepted"] == 8
