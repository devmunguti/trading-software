from __future__ import annotations

from datetime import datetime, timedelta, timezone

from sqlalchemy import and_, or_, select, update

from . import notify
from .db import AlertDeliveryRow, AlertRow, SessionLocal

MAX_ATTEMPTS = 5
RETRY_BASE_SECONDS = 30
SENDING_TIMEOUT = timedelta(minutes=10)


def _deliver(cfg, keys: list[str] | None = None) -> dict[str, int]:
    now = datetime.now(timezone.utc)
    stale_before = now - SENDING_TIMEOUT
    with SessionLocal() as session:
        query = (
            select(AlertDeliveryRow.id)
            .join(AlertRow, AlertRow.id == AlertDeliveryRow.alert_id)
            .where(
                AlertDeliveryRow.next_attempt_at <= now,
                or_(
                    AlertDeliveryRow.status == "pending",
                    and_(
                        AlertDeliveryRow.status == "sending",
                        AlertDeliveryRow.updated_at <= stale_before,
                    ),
                ),
            )
            .order_by(AlertDeliveryRow.id)
            .limit(100)
        )
        if keys is not None:
            if not keys:
                return {"delivered": 0, "failed": 0}
            query = query.where(AlertRow.key.in_(keys))
        delivery_ids = session.scalars(query).all()

    counts = {"delivered": 0, "failed": 0}
    for delivery_id in delivery_ids:
        claimed_at = datetime.now(timezone.utc)
        with SessionLocal() as session:
            claim = session.execute(
                update(AlertDeliveryRow)
                .where(
                    AlertDeliveryRow.id == delivery_id,
                    AlertDeliveryRow.next_attempt_at <= claimed_at,
                    or_(
                        AlertDeliveryRow.status == "pending",
                        and_(
                            AlertDeliveryRow.status == "sending",
                            AlertDeliveryRow.updated_at <= claimed_at - SENDING_TIMEOUT,
                        ),
                    ),
                )
                .values(
                    status="sending",
                    attempts=AlertDeliveryRow.attempts + 1,
                    updated_at=claimed_at,
                )
            )
            if claim.rowcount != 1:
                session.rollback()
                continue
            session.commit()

            delivery = session.get(AlertDeliveryRow, delivery_id)
            alert = session.get(AlertRow, delivery.alert_id) if delivery else None
            if delivery is None or alert is None:
                raise RuntimeError("Claimed alert delivery is missing its alert record")
            channel, payload, title, body, attempts = (
                delivery.channel, delivery.payload, alert.title, alert.body, delivery.attempts,
            )

        if not notify.configured(cfg, channel):
            success = False
            error = "Delivery channel is no longer configured"
            terminal_status = "unconfigured"
        else:
            content = payload if channel == "sms" else body
            success = notify.send_channel(cfg, channel, title, content)
            error = None if success else "Provider delivery failed; see backend logs for details"
            terminal_status = "delivered" if success else "failed"

        completed_at = datetime.now(timezone.utc)
        with SessionLocal() as session:
            delivery = session.get(AlertDeliveryRow, delivery_id)
            if delivery is None:
                raise RuntimeError("Alert delivery disappeared during processing")
            if success:
                delivery.status = "delivered"
                delivery.last_error = None
                counts["delivered"] += 1
            elif terminal_status == "unconfigured":
                delivery.status = terminal_status
                delivery.last_error = error
            elif attempts >= MAX_ATTEMPTS:
                delivery.status = "failed"
                delivery.last_error = error
                counts["failed"] += 1
            else:
                delivery.status = "pending"
                delivery.last_error = error
                delivery.next_attempt_at = completed_at + timedelta(
                    seconds=RETRY_BASE_SECONDS * 2 ** (attempts - 1),
                )
            delivery.updated_at = completed_at
            session.commit()
    return counts


def deliver_alert_keys(cfg, keys: list[str]) -> dict[str, int]:
    return _deliver(cfg, keys)


def deliver_due(cfg) -> dict[str, int]:
    return _deliver(cfg)
