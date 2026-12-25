from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from .db import StorylineEventRow, StorylineRow, StorylineTargetRow
from .engine.levels import LevelBook
from .engine.storylines import progress_percent, select_target, target_reached
from .engine.types import LOWER_TF, Bar, candle_end, fmt_server


def _bar_end(bars: list[Bar], tf: str, index: int) -> int:
    next_t = bars[index + 1].t if index + 1 < len(bars) else None
    return candle_end(tf, bars[index].t, next_t)


def _price_at(bars: list[Bar], tf: str, t: int) -> float | None:
    available = [bar.c for i, bar in enumerate(bars) if _bar_end(bars, tf, i) <= t]
    return available[-1] if available else None


def _levels_at(bars: list[Bar], tf: str, t: int | None, cfg) -> LevelBook:
    available = [
        bar for i, bar in enumerate(bars)
        if t is None or _bar_end(bars, tf, i) <= t
    ]
    book = LevelBook(tf, sig_window=cfg.storyline_sig_window, include_oc=cfg.storyline_include_oc)
    book.run(available)
    return book


def _target_at(bars: dict[str, list[Bar]], tf: str, direction: str,
               current_price: float | None, t: int, cfg) -> float | None:
    if current_price is None:
        return None
    book = _levels_at(bars[tf], tf, t, cfg)
    target = select_target(book.active(), direction, current_price)
    return target.price if target else None


def _storyline_starts(events: list[StorylineEventRow]) -> list[StorylineEventRow]:
    starts = []
    current_direction = None
    for event in events:
        if event.direction != current_direction:
            starts.append(event)
            current_direction = event.direction
    return starts


def _targets(session: Session, storyline_id: int) -> list[StorylineTargetRow]:
    return session.scalars(
        select(StorylineTargetRow)
        .where(StorylineTargetRow.storyline_id == storyline_id)
        .order_by(StorylineTargetRow.sequence)
    ).all()


def _advance_targets(session: Session, row: StorylineRow, bars: list[Bar], cfg) -> None:
    if row.last_evaluated_t is None:
        row.last_evaluated_t = row.start_t - 1
    target_rows = _targets(session, row.id)
    if not target_rows:
        return

    for i, bar in enumerate(bars):
        if bar.t <= row.last_evaluated_t:
            continue
        closed_at = _bar_end(bars, row.tf, i)
        if row.ended_t is not None and closed_at > row.ended_t:
            break
        row.last_evaluated_t = bar.t
        while target_rows[-1].status == "waiting":
            target = target_rows[-1]
            if not target_reached(row.direction, target.price, bar.h, bar.l):
                break

            target.status = "reached"
            target.reached_t = closed_at
            excluded = {item.price for item in target_rows if item.status == "reached" and item.price is not None}
            book = _levels_at(bars[:i + 1], row.tf, None, cfg)
            next_level = select_target(book.active(), row.direction, bar.c, excluded)
            next_target = StorylineTargetRow(
                storyline_id=row.id,
                sequence=target.sequence + 1,
                price=next_level.price if next_level else None,
                status="waiting" if next_level else "none",
                selected_t=closed_at,
            )
            session.add(next_target)
            session.flush()
            target_rows.append(next_target)

    if bars:
        row.last_evaluated_t = max(row.last_evaluated_t, bars[-1].t)


def sync_storylines(session: Session, symbol: str, bars: dict[str, list[Bar]], cfg) -> None:
    for tf in ("MN1", "W1", "D1"):
        events = session.scalars(
            select(StorylineEventRow)
            .where(StorylineEventRow.symbol == symbol, StorylineEventRow.tf == tf)
            .order_by(StorylineEventRow.effective_t, StorylineEventRow.trigger_t, StorylineEventRow.id)
        ).all()
        starts = _storyline_starts(events)
        existing = {
            row.event_id: row for row in session.scalars(
                select(StorylineRow).where(StorylineRow.symbol == symbol, StorylineRow.tf == tf)
            ).all()
        }

        lower_tf = LOWER_TF[tf]
        for event in starts:
            if event.id in existing:
                continue
            start_price = _price_at(bars[lower_tf], lower_tf, event.effective_t)
            row = StorylineRow(
                symbol=symbol,
                tf=tf,
                direction=event.direction,
                event_id=event.id,
                start_t=event.effective_t,
                start_level=event.level_price,
                start_price=start_price,
                last_evaluated_t=event.effective_t - 1,
            )
            session.add(row)
            session.flush()
            first_target = _target_at(bars, tf, event.direction, start_price, event.effective_t, cfg)
            session.add(StorylineTargetRow(
                storyline_id=row.id,
                sequence=1,
                price=first_target,
                status="waiting" if first_target is not None else "none",
                selected_t=event.effective_t,
            ))
            existing[event.id] = row

        for index, event in enumerate(starts):
            row = existing[event.id]
            next_event = starts[index + 1] if index + 1 < len(starts) else None
            previous_end_t = row.ended_t
            row.ended_t = next_event.effective_t if next_event else None
            row.replacement_direction = next_event.direction if next_event else None
            targets = _targets(session, row.id)
            if not targets:
                first_target = _target_at(bars, tf, row.direction, row.start_price, row.start_t, cfg)
                targets = [StorylineTargetRow(
                    storyline_id=row.id,
                    sequence=1,
                    price=first_target,
                    status="waiting" if first_target is not None else "none",
                    selected_t=row.start_t,
                )]
                session.add(targets[0])
                session.flush()
            lifecycle_rewound = (
                previous_end_t != row.ended_t
                and row.ended_t is not None
                and row.last_evaluated_t is not None
                and row.last_evaluated_t >= row.ended_t
            )
            if lifecycle_rewound:
                for target in targets[1:]:
                    session.delete(target)
                first_target = targets[0]
                first_target.status = "waiting" if first_target.price is not None else "none"
                first_target.reached_t = None
                row.last_evaluated_t = row.start_t - 1
            _advance_targets(session, row, bars[tf], cfg)


def update_quote_targets(session: Session, symbol: str, bars: dict[str, list[Bar]],
                         price: float, observed_t: int, cfg) -> None:
    rows = session.scalars(
        select(StorylineRow).where(StorylineRow.symbol == symbol, StorylineRow.ended_t.is_(None))
    ).all()
    for row in rows:
        targets = _targets(session, row.id)
        while targets and targets[-1].status == "waiting":
            current_target = targets[-1]
            if not target_reached(row.direction, current_target.price, price, price):
                break
            current_target.status = "reached"
            current_target.reached_t = observed_t
            excluded = {
                item.price for item in targets
                if item.status == "reached" and item.price is not None
            }
            book = _levels_at(bars[row.tf], row.tf, None, cfg)
            next_level = select_target(book.active(), row.direction, price, excluded)
            next_target = StorylineTargetRow(
                storyline_id=row.id,
                sequence=current_target.sequence + 1,
                price=next_level.price if next_level else None,
                status="waiting" if next_level else "none",
                selected_t=observed_t,
            )
            session.add(next_target)
            session.flush()
            targets.append(next_target)


def storyline_payload(session: Session, row: StorylineRow, current_price: float | None,
                      now_t: int | None = None) -> dict:
    now_t = now_t if now_t is not None else int(datetime.now(timezone.utc).timestamp())
    ended_t = row.ended_t
    elapsed = max(0, (ended_t if ended_t is not None else now_t) - row.start_t)
    targets = _targets(session, row.id)
    current_target = targets[-1] if targets else None
    reached = [item for item in targets if item.status == "reached" and item.price is not None]
    progress_start = reached[-1].price if reached else row.start_price
    progress = progress_percent(
        row.direction,
        progress_start,
        current_target.price if current_target and current_target.status == "waiting" else None,
        current_price,
    )
    outcome = "active" if ended_t is None else "replaced"
    if current_target and current_target.status == "none" and reached:
        outcome = "target reached"
    elif ended_t is not None and reached:
        outcome = "target reached, then replaced"

    return {
        "id": row.id,
        "symbol": row.symbol,
        "timeframe": row.tf,
        "direction": row.direction,
        "start_t": row.start_t,
        "start_date": fmt_server(row.start_t),
        "days_active": elapsed // 86400,
        "starting_level": row.start_level,
        "start_price": row.start_price,
        "current_price": current_price,
        "target_zone": (
            {"price": current_target.price, "status": current_target.status}
            if current_target and current_target.status == "waiting"
            else None
        ),
        "target_status": current_target.status if current_target else "none",
        "progress_percent": progress,
        "would_be_replaced_by": "bearish" if row.direction == "bullish" else "bullish",
        "replaced_by": row.replacement_direction,
        "ended_t": ended_t,
        "ended_date": fmt_server(ended_t) if ended_t is not None else None,
        "active": ended_t is None,
        "outcome": outcome,
        "target_history": [
            {"sequence": item.sequence, "price": item.price, "status": item.status,
             "selected_t": item.selected_t, "reached_t": item.reached_t}
            for item in targets
        ],
    }
