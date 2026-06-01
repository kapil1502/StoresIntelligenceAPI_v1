from datetime import datetime, timezone

from sqlalchemy import text
from sqlalchemy.orm import Session

from app.schemas import HealthResponse, StoreFeedStatus


def get_health(db: Session, start_time: datetime) -> HealthResponse:
    now = datetime.now(timezone.utc)
    uptime_seconds = (now - start_time).total_seconds()

    rows = db.execute(
        text("SELECT store_id, MAX(timestamp) as last_event FROM events GROUP BY store_id")
    ).fetchall()

    stores = []
    for row in rows:
        last_event = row.last_event
        if isinstance(last_event, str):
            last_event = datetime.fromisoformat(last_event.replace("Z", "+00:00"))
        if last_event.tzinfo is None:
            last_event = last_event.replace(tzinfo=timezone.utc)

        lag_minutes = (now - last_event).total_seconds() / 60
        stores.append(
            StoreFeedStatus(
                store_id=row.store_id,
                last_event_timestamp=last_event,
                stale_feed=lag_minutes > 10,
            )
        )

    return HealthResponse(
        status="healthy",
        uptime_seconds=round(uptime_seconds, 2),
        stores=stores,
    )
