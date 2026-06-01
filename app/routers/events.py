from fastapi import APIRouter, Depends, Request
from sqlalchemy.orm import Session

from app.dependencies import get_db
from app.schemas import IngestRequest, IngestResponse
from app.services.ingestion import process_batch

router = APIRouter()


@router.post("/ingest", response_model=IngestResponse)
def ingest_events(
    request_body: IngestRequest,
    request: Request,
    db: Session = Depends(get_db),
):
    request.state.event_count = len(request_body.events)
    return process_batch(db, request_body.events)
