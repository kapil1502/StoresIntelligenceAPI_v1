from __future__ import annotations

from pydantic import BaseModel, Field
from typing import Optional, Dict, List
from datetime import datetime
from enum import Enum


class EventType(str, Enum):
    ENTRY = "ENTRY"
    EXIT = "EXIT"
    ZONE_ENTER = "ZONE_ENTER"
    ZONE_EXIT = "ZONE_EXIT"
    ZONE_DWELL = "ZONE_DWELL"
    BILLING_QUEUE_JOIN = "BILLING_QUEUE_JOIN"
    BILLING_QUEUE_ABANDON = "BILLING_QUEUE_ABANDON"
    REENTRY = "REENTRY"


class EventMetadata(BaseModel):
    queue_depth: Optional[int] = None
    sku_zone: Optional[str] = None
    session_seq: Optional[int] = None


class EventIn(BaseModel):
    event_id: str
    store_id: str
    camera_id: str
    visitor_id: str
    event_type: EventType
    timestamp: datetime
    zone_id: Optional[str] = None
    dwell_ms: int = 0
    is_staff: bool = False
    confidence: float = Field(ge=0.0, le=1.0)
    metadata: Optional[EventMetadata] = None


class IngestRequest(BaseModel):
    events: list[EventIn] = Field(max_length=500)


class FailedEvent(BaseModel):
    index: int
    event_id: Optional[str] = None
    error: str


class IngestResponse(BaseModel):
    accepted: int
    rejected: int
    failed: list[FailedEvent]


# --- Metrics ---

class MetricsResponse(BaseModel):
    store_id: str
    unique_visitors: int
    conversion_rate: float
    avg_dwell_per_zone: dict[str, float]
    queue_depth: int
    abandonment_rate: float
    data_confidence: str


# --- Funnel ---

class FunnelStage(BaseModel):
    stage: str
    count: int
    drop_off_pct: float


class FunnelResponse(BaseModel):
    store_id: str
    stages: list[FunnelStage]


# --- Heatmap ---

class HeatmapZone(BaseModel):
    zone_id: str
    visit_count: int
    avg_dwell_ms: float
    normalized_score: int


class HeatmapResponse(BaseModel):
    store_id: str
    zones: list[HeatmapZone]


# --- Anomalies ---

class Anomaly(BaseModel):
    type: str
    severity: str
    description: str
    suggested_action: str
    detected_at: datetime


class AnomalyResponse(BaseModel):
    store_id: str
    anomalies: list[Anomaly]


# --- Health ---

class StoreFeedStatus(BaseModel):
    store_id: str
    last_event_timestamp: Optional[datetime] = None
    stale_feed: bool


class HealthResponse(BaseModel):
    status: str
    uptime_seconds: float
    stores: list[StoreFeedStatus]
