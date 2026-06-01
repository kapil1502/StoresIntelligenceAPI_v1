from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.dependencies import get_db
from app.schemas import (
    AnomalyResponse,
    FunnelResponse,
    HeatmapResponse,
    MetricsResponse,
)
from app.services.anomalies import get_store_anomalies
from app.services.funnel import get_store_funnel
from app.services.heatmap import get_store_heatmap
from app.services.metrics import get_store_metrics

router = APIRouter()


@router.get("/{store_id}/metrics", response_model=MetricsResponse)
def store_metrics(store_id: str, db: Session = Depends(get_db)):
    return get_store_metrics(db, store_id)


@router.get("/{store_id}/funnel", response_model=FunnelResponse)
def store_funnel(store_id: str, db: Session = Depends(get_db)):
    return get_store_funnel(db, store_id)


@router.get("/{store_id}/heatmap", response_model=HeatmapResponse)
def store_heatmap(store_id: str, db: Session = Depends(get_db)):
    return get_store_heatmap(db, store_id)


@router.get("/{store_id}/anomalies", response_model=AnomalyResponse)
def store_anomalies(store_id: str, db: Session = Depends(get_db)):
    return get_store_anomalies(db, store_id)
