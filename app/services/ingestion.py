from __future__ import annotations

import json

from sqlalchemy import text
from sqlalchemy.orm import Session

from app.schemas import EventIn, FailedEvent, IngestResponse
from app.websocket_manager import manager


def process_batch(db: Session, events: list[EventIn]) -> IngestResponse:
    accepted = 0
    failed: list[FailedEvent] = []

    valid_rows = []
    for i, evt in enumerate(events):
        try:
            valid_rows.append((i, evt))
        except Exception as e:
            failed.append(FailedEvent(index=i, event_id=getattr(evt, "event_id", None), error=str(e)))

    if not valid_rows:
        return IngestResponse(accepted=0, rejected=len(failed), failed=failed)

    for i, evt in valid_rows:
        try:
            metadata_json = evt.metadata.model_dump() if evt.metadata else None
            db.execute(
                text(
                    "INSERT OR REPLACE INTO events "
                    "(event_id, store_id, camera_id, visitor_id, event_type, "
                    "timestamp, zone_id, dwell_ms, is_staff, confidence, metadata) "
                    "VALUES (:event_id, :store_id, :camera_id, :visitor_id, :event_type, "
                    ":timestamp, :zone_id, :dwell_ms, :is_staff, :confidence, :metadata)"
                ),
                {
                    "event_id": evt.event_id,
                    "store_id": evt.store_id,
                    "camera_id": evt.camera_id,
                    "visitor_id": evt.visitor_id,
                    "event_type": evt.event_type.value,
                    "timestamp": evt.timestamp,
                    "zone_id": evt.zone_id,
                    "dwell_ms": evt.dwell_ms,
                    "is_staff": evt.is_staff,
                    "confidence": evt.confidence,
                    "metadata": json.dumps(metadata_json) if metadata_json else None,
                },
            )
            accepted += 1
        except Exception as e:
            failed.append(FailedEvent(index=i, event_id=evt.event_id, error=str(e)))

    db.commit()

    _BROADCAST_TYPES = {"ENTRY", "EXIT", "BILLING_QUEUE_JOIN", "ZONE_DWELL"}
    for _i, evt in valid_rows:
        if evt.event_type.value in _BROADCAST_TYPES:
            manager.broadcast_sync(evt.store_id, {
                "event_id": evt.event_id,
                "store_id": evt.store_id,
                "visitor_id": evt.visitor_id,
                "event_type": evt.event_type.value,
                "timestamp": evt.timestamp.isoformat(),
                "zone_id": evt.zone_id,
                "dwell_ms": evt.dwell_ms,
                "metadata": evt.metadata.model_dump() if evt.metadata else None,
            })

    return IngestResponse(accepted=accepted, rejected=len(failed), failed=failed)


def clear_store_events(db: Session, store_id: str) -> dict:
    """Delete all events for a given store. Returns count of deleted rows."""
    result = db.execute(
        text("DELETE FROM events WHERE store_id = :store_id"),
        {"store_id": store_id},
    )
    db.commit()
    return {"store_id": store_id, "deleted": result.rowcount}
