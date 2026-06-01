from sqlalchemy import text
from sqlalchemy.orm import Session

from app.schemas import FunnelResponse, FunnelStage


def get_store_funnel(db: Session, store_id: str) -> FunnelResponse:
    # Stage 1: Entry (unique visitors who entered, including re-entries)
    entry_count = db.execute(
        text(
            "SELECT COUNT(DISTINCT visitor_id) FROM events "
            "WHERE store_id = :store_id AND is_staff = 0 "
            "AND event_type IN ('ENTRY', 'REENTRY')"
        ),
        {"store_id": store_id},
    ).scalar() or 0

    # Stage 2: Zone Visit (subset of stage 1 who also visited a zone)
    zone_count = db.execute(
        text(
            """
            SELECT COUNT(DISTINCT visitor_id) FROM events
            WHERE store_id = :store_id AND is_staff = 0
              AND event_type = 'ZONE_ENTER'
              AND visitor_id IN (
                  SELECT DISTINCT visitor_id FROM events
                  WHERE store_id = :store_id AND is_staff = 0
                    AND event_type IN ('ENTRY', 'REENTRY')
              )
            """
        ),
        {"store_id": store_id},
    ).scalar() or 0

    # Stage 3: Billing Queue (subset who joined billing queue)
    billing_count = db.execute(
        text(
            """
            SELECT COUNT(DISTINCT visitor_id) FROM events
            WHERE store_id = :store_id AND is_staff = 0
              AND event_type = 'BILLING_QUEUE_JOIN'
              AND visitor_id IN (
                  SELECT DISTINCT visitor_id FROM events
                  WHERE store_id = :store_id AND is_staff = 0
                    AND event_type IN ('ENTRY', 'REENTRY')
              )
            """
        ),
        {"store_id": store_id},
    ).scalar() or 0

    # Stage 4: Purchase (billing zone visitors matched to POS within 5-min window)
    purchase_count = db.execute(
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

    stages_data = [
        ("Entry", entry_count),
        ("Zone Visit", zone_count),
        ("Billing Queue", billing_count),
        ("Purchase", purchase_count),
    ]

    stages = []
    for i, (name, count) in enumerate(stages_data):
        if i == 0:
            drop_off = 0.0
        else:
            prev_count = stages_data[i - 1][1]
            drop_off = (
                round(((prev_count - count) / prev_count) * 100, 2)
                if prev_count > 0
                else 0.0
            )
        stages.append(FunnelStage(stage=name, count=count, drop_off_pct=drop_off))

    return FunnelResponse(store_id=store_id, stages=stages)
