from sqlalchemy import text
from sqlalchemy.orm import Session

from app.schemas import HeatmapResponse, HeatmapZone


def get_store_heatmap(db: Session, store_id: str) -> HeatmapResponse:
    rows = db.execute(
        text(
            """
            SELECT zone_id, COUNT(*) as visit_count, AVG(dwell_ms) as avg_dwell_ms
            FROM events
            WHERE store_id = :store_id AND is_staff = 0
              AND zone_id IS NOT NULL
              AND event_type IN ('ZONE_ENTER', 'ZONE_DWELL')
            GROUP BY zone_id
            """
        ),
        {"store_id": store_id},
    ).fetchall()

    if not rows:
        return HeatmapResponse(store_id=store_id, zones=[])

    max_count = max(row.visit_count for row in rows)

    zones = []
    for row in rows:
        normalized = round((row.visit_count / max_count) * 100) if max_count > 0 else 0
        zones.append(
            HeatmapZone(
                zone_id=row.zone_id,
                visit_count=row.visit_count,
                avg_dwell_ms=round(row.avg_dwell_ms, 2),
                normalized_score=normalized,
            )
        )

    return HeatmapResponse(store_id=store_id, zones=zones)
