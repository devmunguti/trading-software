from __future__ import annotations

from datetime import date, datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError


def market_is_open(*, timezone_name: str, weekdays: list[int], open_time: str,
                   close_time: str, holidays: list[str], now_utc: datetime) -> bool:
    local = now_utc.astimezone(ZoneInfo(timezone_name))
    opening = time.fromisoformat(open_time)
    closing = time.fromisoformat(close_time)
    holiday_dates = {date.fromisoformat(value) for value in holidays}

    if opening < closing:
        session_date = local.date()
        in_hours = opening <= local.time().replace(tzinfo=None) < closing
    elif local.time().replace(tzinfo=None) >= opening:
        session_date = local.date()
        in_hours = True
    else:
        session_date = local.date() - timedelta(days=1)
        in_hours = local.time().replace(tzinfo=None) < closing

    return in_hours and session_date.weekday() in weekdays and session_date not in holiday_dates


def feed_freshness(schedule: dict | None, received_at: datetime | None,
                   now_utc: datetime | None = None) -> dict:
    now_utc = now_utc or datetime.now(timezone.utc)
    if schedule is None:
        return {"market_status": "unknown", "feed_status": "unknown", "age_minutes": None}

    try:
        is_open = market_is_open(
            timezone_name=schedule["timezone"],
            weekdays=schedule["weekdays"],
            open_time=schedule["open_time"],
            close_time=schedule["close_time"],
            holidays=schedule["holidays"],
            now_utc=now_utc,
        )
    except (ValueError, ZoneInfoNotFoundError):
        return {"market_status": "unknown", "feed_status": "unknown", "age_minutes": None}

    if not is_open:
        return {"market_status": "closed", "feed_status": "closed", "age_minutes": None}

    if received_at is None:
        return {"market_status": "open", "feed_status": "stale", "age_minutes": None}
    if received_at.tzinfo is None:
        received_at = received_at.replace(tzinfo=timezone.utc)
    age_minutes = max(0, int((now_utc - received_at.astimezone(timezone.utc)).total_seconds() // 60))
    return {
        "market_status": "open",
        "feed_status": "stale" if age_minutes > schedule["stale_after_minutes"] else "fresh",
        "age_minutes": age_minutes,
    }
