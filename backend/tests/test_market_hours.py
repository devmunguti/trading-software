from datetime import datetime, timezone

from app.market_hours import feed_freshness, market_is_open


def _schedule(**overrides):
    return {
        "timezone": "America/New_York",
        "weekdays": [0, 1, 2, 3, 4],
        "open_time": "09:30",
        "close_time": "16:00",
        "holidays": [],
        "stale_after_minutes": 120,
        **overrides,
    }


def test_market_schedule_respects_timezone_weekends_and_holidays():
    monday_open = datetime(2026, 6, 1, 14, 0, tzinfo=timezone.utc)
    saturday = datetime(2026, 6, 6, 15, 0, tzinfo=timezone.utc)
    schedule = _schedule()
    args = {
        "timezone_name": schedule["timezone"],
        **{key: schedule[key] for key in ("weekdays", "open_time", "close_time", "holidays")},
    }
    assert market_is_open(**args, now_utc=monday_open)
    assert not market_is_open(**args, now_utc=saturday)
    holiday_schedule = _schedule(holidays=["2026-06-01"])
    holiday_args = {
        "timezone_name": holiday_schedule["timezone"],
        **{key: holiday_schedule[key] for key in ("weekdays", "open_time", "close_time", "holidays")},
    }
    assert not market_is_open(**holiday_args, now_utc=monday_open)


def test_feed_warning_is_only_stale_during_configured_open_hours():
    now = datetime(2026, 6, 1, 14, 0, tzinfo=timezone.utc)
    old = datetime(2026, 6, 1, 11, 30, tzinfo=timezone.utc)
    assert feed_freshness(None, old, now)["feed_status"] == "unknown"
    assert feed_freshness(_schedule(), old, now)["feed_status"] == "stale"
    assert feed_freshness(_schedule(), old, datetime(2026, 6, 6, 15, tzinfo=timezone.utc))[
        "feed_status"
    ] == "closed"
