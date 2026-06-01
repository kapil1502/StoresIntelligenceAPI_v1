from datetime import datetime, timezone

from sqlalchemy import text
from sqlalchemy.orm import Session

from app.schemas import Anomaly, AnomalyResponse


def get_store_anomalies(db: Session, store_id: str) -> AnomalyResponse:
    now = datetime.now(timezone.utc)
    anomalies: list[Anomaly] = []

    # 1. Dead Zone: zones with no activity for >30 minutes
    zone_rows = db.execute(
        text(
            """
            SELECT zone_id, MAX(timestamp) as last_activity
            FROM events
            WHERE store_id = :store_id AND zone_id IS NOT NULL
            GROUP BY zone_id
            """
        ),
        {"store_id": store_id},
    ).fetchall()

    for row in zone_rows:
        last_activity = row.last_activity
        if isinstance(last_activity, str):
            last_activity = datetime.fromisoformat(last_activity.replace("Z", "+00:00"))
        if last_activity.tzinfo is None:
            last_activity = last_activity.replace(tzinfo=timezone.utc)

        minutes_since = (now - last_activity).total_seconds() / 60
        if minutes_since > 30:
            anomalies.append(
                Anomaly(
                    type="DEAD_ZONE",
                    severity="WARN",
                    description=f"Zone '{row.zone_id}' has had no activity for {int(minutes_since)} minutes",
                    suggested_action=f"Investigate zone {row.zone_id} — no customer activity for over 30 minutes. Consider repositioning displays or checking camera feed.",
                    detected_at=now,
                )
            )

    # 2. Queue Spike: latest queue_depth > 8
    latest_queue = db.execute(
        text(
            """
            SELECT json_extract(metadata, '$.queue_depth') as qd
            FROM events
            WHERE store_id = :store_id AND event_type = 'BILLING_QUEUE_JOIN'
              AND metadata IS NOT NULL
            ORDER BY timestamp DESC
            LIMIT 1
            """
        ),
        {"store_id": store_id},
    ).fetchone()

    if latest_queue and latest_queue.qd is not None and latest_queue.qd > 8:
        anomalies.append(
            Anomaly(
                type="QUEUE_SPIKE",
                severity="CRITICAL",
                description=f"Queue depth has spiked to {latest_queue.qd} people",
                suggested_action=f"Open additional billing counter. Current queue depth: {latest_queue.qd}.",
                detected_at=now,
            )
        )

    # 3. Conversion Drop: current rate vs 7-day rolling average
    # Current conversion rate
    unique_visitors = db.execute(
        text(
            "SELECT COUNT(DISTINCT visitor_id) FROM events "
            "WHERE store_id = :store_id AND is_staff = 0 "
            "AND event_type IN ('ENTRY', 'REENTRY')"
        ),
        {"store_id": store_id},
    ).scalar() or 0

    if unique_visitors > 0:
        converted_now = db.execute(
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

        current_rate = converted_now / unique_visitors

        # 7-day average: visitors from events older than today
        historical_visitors = db.execute(
            text(
                """
                SELECT COUNT(DISTINCT visitor_id) FROM events
                WHERE store_id = :store_id AND is_staff = 0
                  AND event_type IN ('ENTRY', 'REENTRY')
                  AND timestamp < date('now', '-1 day')
                  AND timestamp >= date('now', '-8 days')
                """
            ),
            {"store_id": store_id},
        ).scalar() or 0

        if historical_visitors > 0:
            historical_converted = db.execute(
                text(
                    """
                    SELECT COUNT(DISTINCT b.visitor_id)
                    FROM (
                        SELECT visitor_id, MAX(REPLACE(timestamp, '+00:00', '')) as billing_time
                        FROM events
                        WHERE store_id = :store_id AND is_staff = 0
                          AND zone_id = 'BILLING'
                          AND event_type IN ('ZONE_ENTER', 'ZONE_DWELL', 'BILLING_QUEUE_JOIN')
                          AND timestamp < date('now', '-1 day')
                          AND timestamp >= date('now', '-8 days')
                        GROUP BY visitor_id
                    ) b
                    JOIN pos_transactions p
                      ON p.store_id = :store_id
                      AND REPLACE(p.timestamp, '+00:00', '') >= b.billing_time
                      AND REPLACE(p.timestamp, '+00:00', '') <= datetime(b.billing_time, '+5 minutes')
                    """
                ),
                {"store_id": store_id},
            ).scalar() or 0

            avg_7d_rate = historical_converted / historical_visitors

            if avg_7d_rate > 0:
                ratio = current_rate / avg_7d_rate
                if ratio < 0.5:
                    drop_pct = round((1 - ratio) * 100, 1)
                    anomalies.append(
                        Anomaly(
                            type="CONVERSION_DROP",
                            severity="CRITICAL",
                            description=f"Conversion rate dropped {drop_pct}% below 7-day average",
                            suggested_action="Conversion rate has dropped significantly below the 7-day average. Review store layout changes, staffing levels, and product availability.",
                            detected_at=now,
                        )
                    )
                elif ratio < 0.7:
                    drop_pct = round((1 - ratio) * 100, 1)
                    anomalies.append(
                        Anomaly(
                            type="CONVERSION_DROP",
                            severity="WARN",
                            description=f"Conversion rate dropped {drop_pct}% below 7-day average",
                            suggested_action="Conversion rate is trending below the 7-day average. Monitor closely and review staffing levels.",
                            detected_at=now,
                        )
                    )

    return AnomalyResponse(store_id=store_id, anomalies=anomalies)
