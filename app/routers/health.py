from fastapi import APIRouter, Depends, Request
from sqlalchemy.orm import Session

from app.config import settings
from app.database import engine
from app.dependencies import get_db
from app.schemas import HealthResponse
from app.services.health import get_health
from app.services.pos_loader import load_pos_data

router = APIRouter()


@router.get("/health", response_model=HealthResponse)
def health_check(request: Request, db: Session = Depends(get_db)):
    return get_health(db, request.app.state.start_time)


@router.post("/admin/reload-pos")
def reload_pos():
    """Reload POS transactions from CSV (clears existing data first)."""
    load_pos_data(
        engine,
        settings.pos_csv_path,
        force_reload=True,
        fallback_path=settings.pos_csv_fallback,
        store_map=settings.pos_store_map,
    )
    return {"status": "ok", "message": "POS data reloaded"}
