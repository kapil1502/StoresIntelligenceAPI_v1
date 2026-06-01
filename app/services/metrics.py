from sqlalchemy import text
from sqlalchemy.orm import Session

from app.schemas import MetricsResponse


def get_store_metrics(db: Session, store_id: str) -> MetricsResponse:
    # Unique visitors (non-staff who entered)
    unique_visitors = db.execute(
        text(
            "SELECT COUNT(DISTINCT visitor_id) FROM events "
            "WHERE store_id = :store_id AND is_staff = 0 "
            "AND event_type IN ('ENTRY', 'REENTRY')"
        ),
        {"store_id": store_id},
    ).scalar() or 0

    # Data confidence
    data_confidence = "low" if unique_visitors < 20 else "high"

    # Conversion rate: billing zone visitors matched to POS within 5-min window
    converted = db.execute(
        text(
            """
            SELECT COUNT(DISTINCT b.visitor_id)
            FROM (
                SELECT visitor_id, MAX(REPLACE(timestamp, '+00:00', '')) as billing_time
                FROM events
                WHERE store_id = :store_id AND is_staff = 0
                  AND zone_id = 'BILLING'
                  AND event_type IN ('ZONE_ENTER', 'ZONE_DWELL', 'BILLING_QUEUE_JOIN')
                GROUP BY visitor_id
            ) b
            JOIN pos_transactions p
              ON p.store_id = :store_id
              AND REPLACE(REPLACE(p.timestamp, '+00:00', ''), 'T', ' ') >= b.billing_time
              AND REPLACE(REPLACE(p.timestamp, '+00:00', ''), 'T', ' ') <= datetime(b.billing_time, '+5 minutes')
            """
        ),
        {"store_id": store_id},
    ).scalar() or 0

    conversion_rate = round(converted / unique_visitors, 4) if unique_visitors > 0 else 0.0

    # Average dwell per zone
    dwell_rows = db.execute(
        text(
            "SELECT zone_id, AVG(dwell_ms) as avg_dwell FROM events "
            "WHERE store_id = :store_id AND is_staff = 0 "
            "AND event_type = 'ZONE_DWELL' AND zone_id IS NOT NULL "
            "GROUP BY zone_id"
        ),
        {"store_id": store_id},
    ).fetchall()

    avg_dwell_per_zone = {row.zone_id: round(row.avg_dwell, 2) for row in dwell_rows}

    # Queue depth: visitors who joined billing queue but haven't abandoned or exited since
    queue_depth = db.execute(
        text(
            """
            SELECT COUNT(DISTINCT visitor_id) FROM events
            WHERE store_id = :store_id
              AND event_type = 'BILLING_QUEUE_JOIN'
              AND visitor_id NOT IN (
                  SELECT e2.visitor_id FROM events e2
                  WHERE e2.store_id = :store_id
                    AND e2.event_type IN ('BILLING_QUEUE_ABANDON', 'EXIT')
                    AND e2.timestamp > (
                        SELECT MAX(e3.timestamp) FROM events e3
                        WHERE e3.store_id = :store_id
                          AND e3.event_type = 'BILLING_QUEUE_JOIN'
                          AND e3.visitor_id = e2.visitor_id
                    )
              )
            """
        ),
        {"store_id": store_id},
    ).scalar() or 0

    # Abandonment rate
    billing_queue_visitors = db.execute(
        text(
            "SELECT COUNT(DISTINCT visitor_id) FROM events "
            "WHERE store_id = :store_id AND is_staff = 0 "
            "AND event_type = 'BILLING_QUEUE_JOIN'"
        ),
        {"store_id": store_id},
    ).scalar() or 0

    abandoned_visitors = db.execute(
        text(
            "SELECT COUNT(DISTINCT visitor_id) FROM events "
            "WHERE store_id = :store_id AND is_staff = 0 "
            "AND event_type = 'BILLING_QUEUE_ABANDON'"
        ),
        {"store_id": store_id},
    ).scalar() or 0

    abandonment_rate = (
        round(abandoned_visitors / billing_queue_visitors, 4)
        if billing_queue_visitors > 0
        else 0.0
    )

    return MetricsResponse(
        store_id=store_id,
        unique_visitors=unique_visitors,
        conversion_rate=conversion_rate,
        avg_dwell_per_zone=avg_dwell_per_zone,
        queue_depth=queue_depth,
        abandonment_rate=abandonment_rate,
        data_confidence=data_confidence,
    )
