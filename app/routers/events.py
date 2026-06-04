from fastapi import APIRouter, Depends, Request
from sqlalchemy.orm import Session

from app.dependencies import get_db
from app.schemas import IngestRequest, IngestResponse
from app.services.ingestion import clear_store_events as _clear_store_events, process_batch

router = APIRouter()


@router.post("/ingest", response_model=IngestResponse)
def ingest_events(
    request_body: IngestRequest,
    request: Request,
    db: Session = Depends(get_db),
):
    request.state.event_count = len(request_body.events)
    return process_batch(db, request_body.events)


@router.delete("/store/{store_id}")
def clear_events(store_id: str, db: Session = Depends(get_db)):
    """Delete all events for a store so data can be re-ingested cleanly."""
    return _clear_store_events(db, store_id)
