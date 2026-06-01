from __future__ import annotations

import pytest
from datetime import datetime, timezone
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.main import app
from app.models import Base
from app.dependencies import get_db


@pytest.fixture
def db_engine():
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    return engine


@pytest.fixture
def db_session(db_engine):
    Session = sessionmaker(bind=db_engine)
    session = Session()
    yield session
    session.close()


@pytest.fixture
def client(db_session):
    def override_get_db():
        yield db_session

    app.dependency_overrides[get_db] = override_get_db
    app.state.start_time = datetime.now(timezone.utc)
    with TestClient(app) as c:
        yield c
    app.dependency_overrides.clear()


def make_event(
    event_id: str,
    store_id: str = "STORE_BLR_002",
    visitor_id: str = "VIS_001",
    event_type: str = "ENTRY",
    timestamp: str = None,
    zone_id: str = None,
    dwell_ms: int = 0,
    is_staff: bool = False,
    confidence: float = 0.9,
    camera_id: str = "CAM_ENTRY_01",
    metadata: dict = None,
) -> dict:
    if timestamp is None:
        timestamp = datetime.now(timezone.utc).isoformat()
    return {
        "event_id": event_id,
        "store_id": store_id,
        "camera_id": camera_id,
        "visitor_id": visitor_id,
        "event_type": event_type,
        "timestamp": timestamp,
        "zone_id": zone_id,
        "dwell_ms": dwell_ms,
        "is_staff": is_staff,
        "confidence": confidence,
        "metadata": metadata,
    }


def seed_pos_transaction(db_session, txn_id, store_id, timestamp_str, amount=999.0):
    db_session.execute(
        text(
            "INSERT OR IGNORE INTO pos_transactions "
            "(transaction_id, store_id, timestamp, amount, visitor_id) "
            "VALUES (:tid, :sid, :ts, :amt, NULL)"
        ),
        {"tid": txn_id, "sid": store_id, "ts": timestamp_str, "amt": amount},
    )
    db_session.commit()
