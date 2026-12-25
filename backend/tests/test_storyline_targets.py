from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from app.config import Settings
from app.db import Base, StorylineEventRow, StorylineRow, StorylineTargetRow
from app.engine.levels import Level
from app.engine.types import Bar
from app.engine.storylines import (
    progress_percent,
    replacement_direction,
    select_target,
    target_reached,
)
from app.engine.types import candle_end
from app.storylines import _advance_targets, storyline_payload, sync_storylines


def _level(price: float, role: str) -> Level:
    return Level("D1", price, role, "av", 0, 1, 0, role, usable=True)


def test_no_unbroken_target_returns_no_level():
    levels = [_level(1.2, "support"), _level(1.1, "resistance")]
    assert select_target(levels, "bullish", 1.2) is None


def test_bullish_and_bearish_targets_choose_nearest_unbroken_level():
    levels = [
        _level(1.3, "resistance"),
        _level(1.25, "resistance"),
        _level(1.1, "support"),
        _level(1.15, "support"),
    ]
    assert select_target(levels, "bullish", 1.2).price == 1.25
    assert select_target(levels, "bearish", 1.2).price == 1.15


def test_reached_target_and_replacement_are_explicit():
    assert target_reached("bullish", 1.25, high=1.26, low=1.2)
    assert target_reached("bearish", 1.15, high=1.2, low=1.14)
    assert replacement_direction("bullish", "bearish") == "bearish"
    assert replacement_direction("bullish", "bullish") is None


def test_progress_is_bounded_and_unavailable_without_a_target():
    assert progress_percent("bullish", 1.2, 1.3, 1.25) == 50.0
    assert progress_percent("bearish", 1.2, 1.1, 1.14) == 60.0
    assert progress_percent("bullish", 1.2, None, 1.25) is None


def test_candle_end_does_not_extend_across_market_gaps():
    friday_open = 1_700_000_000
    assert candle_end("D1", friday_open, friday_open + 3 * 86400) == friday_open + 86400
    assert candle_end("D1", friday_open, friday_open + 23 * 3600) == friday_open + 23 * 3600


def test_persisted_target_reaches_and_storyline_history_records_replacement():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    cfg = Settings(_env_file=None)
    base = 1_700_000_000
    with Session(engine) as session:
        event = StorylineEventRow(
            symbol="EURUSD", tf="D1", direction="bullish", trigger_t=base,
            effective_t=base, candle_t=base, level_price=1.1, strength="strong",
        )
        session.add(event)
        session.flush()
        storyline = StorylineRow(
            symbol="EURUSD", tf="D1", direction="bullish", event_id=event.id,
            start_t=base, start_level=1.1, start_price=1.1, last_evaluated_t=base - 1,
        )
        session.add(storyline)
        session.flush()
        session.add(StorylineTargetRow(
            storyline_id=storyline.id, sequence=1, price=1.2,
            status="waiting", selected_t=base,
        ))
        _advance_targets(session, storyline, [Bar(base, 1.1, 1.21, 1.05, 1.19)], cfg)
        session.flush()

        targets = session.scalars(
            select(StorylineTargetRow)
            .where(StorylineTargetRow.storyline_id == storyline.id)
            .order_by(StorylineTargetRow.sequence)
        ).all()
        assert [(target.status, target.price) for target in targets] == [
            ("reached", 1.2), ("none", None),
        ]
        assert storyline_payload(session, storyline, 1.19, now_t=base + 86400)["outcome"] == "target reached"

        replacement_time = base + 86400
        session.add(StorylineEventRow(
            symbol="GBPUSD", tf="D1", direction="bullish", trigger_t=base,
            effective_t=base, candle_t=base, level_price=1.1, strength="strong",
        ))
        session.add(StorylineEventRow(
            symbol="GBPUSD", tf="D1", direction="bearish", trigger_t=replacement_time,
            effective_t=replacement_time, candle_t=replacement_time, level_price=1.2, strength="strong",
        ))
        session.flush()
        sync_storylines(session, "GBPUSD", {
            "MN1": [], "W1": [],
            "D1": [Bar(base, 1.1, 1.2, 1.0, 1.15), Bar(replacement_time, 1.15, 1.2, 1.1, 1.12)],
            "H4": [], "H1": [],
        }, cfg)
        session.flush()
        old = session.scalars(
            select(StorylineRow).where(StorylineRow.symbol == "GBPUSD", StorylineRow.start_t == base)
        ).one()
        payload = storyline_payload(session, old, 1.12, now_t=replacement_time + 1)
        assert old.ended_t == replacement_time
        assert payload["replaced_by"] == "bearish"
        assert payload["outcome"] == "replaced"
