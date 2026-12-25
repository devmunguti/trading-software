from __future__ import annotations

import hashlib
import json
from datetime import datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo

from sqlalchemy import or_, select, update
from sqlalchemy.orm import Session

from . import notify
from .db import AlertDeliveryRow, AlertRow, AlertRuleRow

GRADE_ORDER = {"F": 0, "C": 1, "B": 2, "A": 3, "A+": 4}


def _quiet_now(rule: AlertRuleRow, now: datetime) -> bool:
    if rule.quiet_start is None or rule.quiet_end is None:
        return False
    local_time = now.astimezone(ZoneInfo(rule.timezone)).time().replace(tzinfo=None)
    quiet_start = time.fromisoformat(rule.quiet_start)
    quiet_end = time.fromisoformat(rule.quiet_end)
    if quiet_start < quiet_end:
        return quiet_start <= local_time < quiet_end
    return local_time >= quiet_start or local_time < quiet_end


def _matches(rule: AlertRuleRow, *, grade: str | None, distance_pips: float | None) -> bool:
    if rule.kind == "setup_grade":
        if grade is None or rule.minimum_grade is None:
            return False
        return GRADE_ORDER.get(grade, -1) >= GRADE_ORDER.get(rule.minimum_grade, 99)
    if rule.kind in ("level_distance", "target_distance"):
        return distance_pips is not None and rule.threshold_pips is not None \
            and distance_pips <= rule.threshold_pips
    return True


def trigger_rules(session: Session, *, symbol: str, kind: str, event_key: str,
                  title: str, body: str, cfg, grade: str | None = None,
                  distance_pips: float | None = None,
                  now: datetime | None = None) -> list[str]:
    now = now or datetime.now(timezone.utc)
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    rule_rows = session.scalars(
        select(AlertRuleRow).where(
            AlertRuleRow.symbol == symbol,
            AlertRuleRow.kind == kind,
            AlertRuleRow.enabled.is_(True),
        )
    ).all()
    created_keys = []
    for rule in rule_rows:
        if not _matches(rule, grade=grade, distance_pips=distance_pips) or _quiet_now(rule, now):
            continue
        event_hash = hashlib.sha256(event_key.encode("utf-8")).hexdigest()[:24]
        alert_key = f"rule:{rule.id}:{kind}:{event_hash}"
        if session.scalar(select(AlertRow.id).where(AlertRow.key == alert_key)) is not None:
            continue

        claim = session.execute(
            update(AlertRuleRow)
            .where(
                AlertRuleRow.id == rule.id,
                or_(AlertRuleRow.cooldown_until.is_(None), AlertRuleRow.cooldown_until <= now),
            )
            .values(cooldown_until=now + timedelta(minutes=rule.cooldown_minutes))
            .execution_options(synchronize_session=False)
        )
        if claim.rowcount != 1:
            continue

        alert = AlertRow(key=alert_key, kind="rule", symbol=symbol, title=title[:200], body=body)
        session.add(alert)
        session.flush()
        for channel in json.loads(rule.channels):
            configured = notify.configured(cfg, channel)
            session.add(AlertDeliveryRow(
                alert_id=alert.id,
                owner_id=rule.owner_id,
                channel=channel,
                payload=f"{title}: {body}"[:600] if channel in ("sms", "browser_push") else "",
                status="pending" if configured else "unconfigured",
                last_error=None if configured else "Delivery channel is not configured",
            ))
        created_keys.append(alert_key)
    return created_keys
