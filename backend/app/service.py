"""Orchestration: ingest -> analysis -> alerts. Pure functions of (session, payload, settings)."""
from __future__ import annotations

import json
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

from sqlalchemy import select

from .alert_rules import trigger_rules
from .config import KILLZONES, resolve_pip
from .db import (AlertDeliveryRow, AlertRow, DealRow, SetupRow, StorylineEventRow,
                 StorylineRow, StorylineTargetRow, SymbolMeta, load_bars, upsert_candles)
from .engine.levels import LevelBook
from .engine.setup import detect_confirmation
from .engine.storyline import events_for
from .engine.types import LOWER_TF, TF_SECONDS, Bar, fmt_server
from .messages import (brief_msg, setup_msg, sl_update_msg, status_msg, storyline_msg,
                       trade_closed_msg, warning_msg)
from .notify import Message
from . import notify
from .storylines import sync_storylines, update_quote_targets

LIMITS = {"MN1": 120, "W1": 320, "D1": 700, "H4": 1600, "H1": 2600}


# ---------------------------------------------------------------- helpers
def _bars(session, symbol: str) -> dict[str, list[Bar]]:
    return {tf: load_bars(session, symbol, tf, n) for tf, n in LIMITS.items()}


def compute_storylines(bars: dict[str, list[Bar]], cfg) -> dict[str, list]:
    out = {}
    for tf in ("MN1", "W1", "D1"):
        lower = LOWER_TF[tf]
        out[tf] = events_for(tf, bars[tf], bars[lower], cfg) if bars[tf] and bars[lower] else []
    return out


def _dir(events: dict, tf: str) -> str | None:
    return events[tf][-1].direction if events.get(tf) else None


def alignment_text(events: dict) -> str:
    dirs = [_dir(events, tf) for tf in ("MN1", "W1", "D1")]
    known = [d for d in dirs if d]
    if len(known) == 3 and len(set(known)) == 1:
        return f"Monthly/Weekly/Daily all {known[0]} - aligned, expect larger moves"
    if len(known) >= 2 and len(set(known)) == 1:
        return f"Available storylines all {known[0]}"
    if len(set(known)) > 1:
        return "Mixed storylines - expect pullbacks / consolidation"
    return "No storylines yet"


def guidance(events: dict) -> list[str]:
    d, w = _dir(events, "D1"), _dir(events, "W1")
    if not d:
        return ["No daily storyline: nothing to trade by the course rules. Wait."]
    side, ent, obs = ("sells", "resistance", "support") if d == "bearish" else ("buys", "support", "resistance")
    out = [f"Daily storyline {d}: look for {side} from H4 {ent} levels; H4 {obs} levels are obstacles (pullback zones).",
           f"Expected draw: previous day {'low' if d == 'bearish' else 'high'}."]
    if w and w != d:
        wside = "buys" if w == "bullish" else "sells"
        out.append(f"Daily goes AGAINST weekly {w}: treat it as a pullback; expect {wside} reactions at weekly/daily "
                   f"{'support' if w == 'bullish' else 'resistance'} zones.")
    elif w == d:
        out.append("Weekly agrees with daily: continuation is the higher-probability side.")
    return out


def _ev(e) -> dict | None:
    if not e:
        return None
    return {"direction": e.direction, "since": fmt_server(e.effective_t), "since_t": e.effective_t,
            "level": round(e.level_price, 5),
            "strength": e.strength, "candle": fmt_server(e.candle_t)}


def snapshot(session, symbol: str, cfg, bars=None, events=None) -> dict:
    bars = bars or _bars(session, symbol)
    events = events or compute_storylines(bars, cfg)
    price = bars["H1"][-1].c if bars["H1"] else (bars["H4"][-1].c if bars["H4"] else None)
    levels: dict = {}
    for tf, sig in (("W1", 2), ("D1", 2), ("H4", 1)):
        if not bars[tf] or price is None:
            continue
        book = LevelBook(tf, sig_window=sig, include_oc=(tf == "H4"))
        book.run(bars[tf][-300:])
        res = sorted(lv.price for lv in book.active("resistance") if lv.price > price)[:2]
        sup = sorted((lv.price for lv in book.active("support") if lv.price < price), reverse=True)[:2]
        levels[tf] = {"resistance": res, "support": sup}
    pd = None
    if bars["D1"]:
        pd = {"high": bars["D1"][-1].h, "low": bars["D1"][-1].l, "day": fmt_server(bars["D1"][-1].t)}
    recent = max(((event, tf) for tf, event_list in events.items() for event in event_list),
                 key=lambda item: item[0].effective_t, default=None)
    if recent:
        recent_bias = f"{recent[1]} {recent[0].direction} (storyline level {recent[0].level_price:.5f})"
    else:
        recent_bias = "No storyline bias identified in the available history"
    recent_h1 = bars["H1"][-6:]
    if len(recent_h1) >= 2:
        change = recent_h1[-1].c - recent_h1[0].c
        price_direction = "rising" if change > 0 else "falling" if change < 0 else "sideways"
        price_direction += f" over the last {len(recent_h1) - 1} completed H1 bars"
    else:
        price_direction = "not enough completed H1 bars to estimate"
    last = session.execute(select(SetupRow).where(SetupRow.symbol == symbol)
                           .order_by(SetupRow.id.desc()).limit(1)).scalars().first()
    return {
        "symbol": symbol, "price": price,
        "storylines": {tf: _ev(events[tf][-1] if events.get(tf) else None) for tf in ("MN1", "W1", "D1")},
        "alignment": alignment_text(events), "guidance": guidance(events), "levels": levels, "pd": pd,
        "recent_bias": recent_bias, "price_direction": price_direction,
        "last_setup": None if not last else {"id": last.id, "side": last.side, "entry": last.entry, "sl": last.sl,
                                              "tp": last.tp, "status": last.status, "sl_stage": last.sl_stage,
                                              "grade": last.grade,
                                              "signal_candle": fmt_server(last.h4_t)},
    }


def _record(session, msgs: list[Message], cfg) -> list[Message]:
    fresh = []
    for m in msgs:
        if session.bind.dialect.name == "postgresql":
            from sqlalchemy.dialects.postgresql import insert
        else:
            from sqlalchemy.dialects.sqlite import insert
        statement = insert(AlertRow).values(
            key=m.key, kind=m.kind, symbol=m.symbol, title=m.title[:200], body=m.body,
        ).on_conflict_do_nothing(index_elements=["key"])
        if session.execute(statement).rowcount == 0:
            continue
        alert = session.scalar(select(AlertRow).where(AlertRow.key == m.key))
        if alert is None:
            raise RuntimeError("Inserted alert could not be loaded")
        for channel in notify.enabled_channels(cfg, m.kind):
            session.add(AlertDeliveryRow(
                alert_id=alert.id,
                channel=channel,
                payload=m.title if channel == "email" else m.sms,
                status="pending" if notify.configured(cfg, channel) else "unconfigured",
                last_error=None if notify.configured(cfg, channel) else "Delivery channel is not configured",
            ))
        fresh.append(m)
    return fresh


# ---------------------------------------------------------------- ingest bars
def ingest_bars(session, p, cfg) -> tuple[dict, list[Message]]:
    pip = resolve_pip(p.symbol, p.point, p.digits, cfg.pips())
    now = datetime.now(timezone.utc)
    meta = session.get(SymbolMeta, p.symbol)
    if meta is None:
        meta = SymbolMeta(symbol=p.symbol, point=p.point, digits=p.digits, pip=pip,
                          utc_offset=p.server_utc_offset, updated_at=now)
        session.add(meta)
    else:
        meta.point, meta.digits, meta.pip = p.point, p.digits, pip
        meta.utc_offset, meta.updated_at = p.server_utc_offset, now
    if not p.backfill:
        meta.last_live_received_at = now
    rows = [{"symbol": p.symbol, "tf": p.tf, "t": int(r[0]), "o": r[1], "h": r[2], "l": r[3], "c": r[4],
             "v": int(r[5])} for r in p.bars]
    upsert_candles(session, rows)
    session.commit()
    info = {"stored": len(rows), "analysed": False}
    if not p.final:
        return info, []
    msgs = analyse(session, p.symbol, p.tf, p.backfill, cfg, pip, p.server_utc_offset)
    msgs = _record(session, msgs, cfg)
    session.commit()
    info["analysed"] = True
    info["alerts"] = [m.key for m in msgs]
    return info, msgs


def analyse(session, symbol: str, tf: str, backfill: bool, cfg, pip: float, offset: int) -> list[Message]:
    msgs: list[Message] = []
    bars = _bars(session, symbol)
    events = None
    if tf in ("MN1", "W1", "D1", "H4"):
        events = compute_storylines(bars, cfg)
        existing_events = {
            (row.tf, row.direction, row.trigger_t)
            for row in session.scalars(
                select(StorylineEventRow).where(StorylineEventRow.symbol == symbol)
            )
        }
        msgs += _store_events(session, symbol, events, bars, backfill)
        sync_storylines(session, symbol, bars, cfg)
        if not backfill:
            for event_tf, event_list in events.items():
                lower = LOWER_TF[event_tf]
                newest_lower = bars[lower][-1].t if bars[lower] else 0
                for event in event_list:
                    event_key = (event_tf, event.direction, event.trigger_t)
                    if event_key in existing_events or event.trigger_t < newest_lower - 2 * TF_SECONDS[lower]:
                        continue
                    trigger_rules(
                        session, symbol=symbol, kind="new_storyline",
                        event_key=f"{event_tf}:{event.direction}:{event.trigger_t}",
                        title=f"New {event_tf} {event.direction} storyline · {symbol}",
                        body=f"A {event_tf} {event.direction} storyline was identified at {event.level_price:.5f}.",
                        cfg=cfg,
                    )
            directions = [_dir(events, timeframe) for timeframe in ("MN1", "W1", "D1")]
            if len(directions) == 3 and directions[0] and len(set(directions)) == 1:
                key = ":".join(str(events[timeframe][-1].effective_t) for timeframe in ("MN1", "W1", "D1"))
                trigger_rules(
                    session, symbol=symbol, kind="aligned", event_key=key,
                    title=f"Monthly, weekly, and daily aligned · {symbol}",
                    body=f"All three active storylines are {directions[0]}.",
                    cfg=cfg,
                )
    if tf == "H4" and not backfill and events is not None:
        setup, checks = detect_confirmation(h4=bars["H4"], h1=bars["H1"], d1=bars["D1"], daily_dir=_dir(events, "D1"),
                                            weekly_dir=_dir(events, "W1"), pip=pip, utc_offset=offset, cfg=cfg)
        if setup:
            _apply_storyline_target(setup, events.get("D1", []), pip)
            exists = session.execute(select(SetupRow.id).where(
                SetupRow.symbol == symbol, SetupRow.h4_t == setup["h4_t"], SetupRow.side == setup["side"])).first()
            if not exists:
                row = SetupRow(symbol=symbol, side=setup["side"], h4_t=setup["h4_t"], entry=setup["entry"],
                               sl=setup["sl"], initial_sl=setup["sl"], tp=setup["tp"], rr=setup["rr"],
                               expiry_t=setup["expiry_t"], grade=setup["grade"],
                               detail=json.dumps({"setup": setup, "checks": checks}))
                session.add(row)
                session.flush()
                msgs.append(setup_msg(symbol, setup, checks))
                trigger_rules(
                    session, symbol=symbol, kind="setup_grade", event_key=str(row.id),
                    title=f"Setup grade {row.grade} · {symbol}",
                    body=f"The system created a {row.side} setup candidate at {row.entry:.5f}. "
                         "This is not an order or a confirmed fill.",
                    grade=row.grade, cfg=cfg,
                )
    if tf == "D1" and not backfill and cfg.daily_brief and bars["D1"]:
        snap = snapshot(session, symbol, cfg, bars, events or compute_storylines(bars, cfg))
        msgs.append(brief_msg(symbol, snap, f"brief:{symbol}:{bars['D1'][-1].t}"))
    if tf == "H1" and not backfill:
        msgs += _update_setups(session, symbol, bars["H1"], cfg)
    return msgs


def refresh_storyline_history(session, symbol: str, cfg) -> dict[str, list[Bar]]:
    bars = _bars(session, symbol)
    events = compute_storylines(bars, cfg)
    _store_events(session, symbol, events, bars, backfill=True)
    sync_storylines(session, symbol, bars, cfg)
    return bars


def on_quote(session, symbol: str, bid: float, ask: float, observed_t: int, cfg) -> None:
    bars = _bars(session, symbol)
    meta = session.get(SymbolMeta, symbol)
    if meta is None or meta.pip <= 0:
        raise RuntimeError(f"Missing pip metadata for quote symbol {symbol}")
    price = (bid + ask) / 2
    update_quote_targets(session, symbol, bars, price, observed_t, cfg)

    for tf in ("W1", "D1", "H4"):
        if not bars[tf]:
            continue
        sig_window = cfg.storyline_sig_window if tf != "H4" else 1
        include_oc = cfg.storyline_include_oc if tf != "H4" else True
        book = LevelBook(tf, sig_window=sig_window, include_oc=include_oc)
        book.run(bars[tf][-300:])
        nearest = min(book.active(), key=lambda level: abs(level.price - price), default=None)
        if nearest is None:
            continue
        distance = abs(nearest.price - price) / meta.pip
        trigger_rules(
            session, symbol=symbol, kind="level_distance",
            event_key=f"{observed_t}:{tf}:{nearest.price:.8f}",
            title=f"Price near {tf} {nearest.role} level · {symbol}",
            body=f"Mid-price {price:.5f} is {distance:.1f} pips from a system-detected {tf} level at "
                 f"{nearest.price:.5f}.",
            distance_pips=distance, cfg=cfg,
        )

    active_targets = session.execute(
        select(StorylineRow, StorylineTargetRow)
        .join(StorylineTargetRow, StorylineTargetRow.storyline_id == StorylineRow.id)
        .where(
            StorylineRow.symbol == symbol,
            StorylineRow.ended_t.is_(None),
            StorylineTargetRow.status == "waiting",
        )
    ).all()
    nearest_target = min(
        active_targets,
        key=lambda item: abs(item[1].price - price) if item[1].price is not None else float("inf"),
        default=None,
    )
    if nearest_target and nearest_target[1].price is not None:
        storyline, target = nearest_target
        distance = abs(target.price - price) / meta.pip
        trigger_rules(
            session, symbol=symbol, kind="target_distance",
            event_key=f"{observed_t}:{storyline.id}:{target.sequence}",
            title=f"Price near {storyline.tf} target · {symbol}",
            body=f"Mid-price {price:.5f} is {distance:.1f} pips from the saved target estimate at {target.price:.5f}.",
            distance_pips=distance, cfg=cfg,
        )


def _apply_storyline_target(setup: dict, daily_events: list, pip: float) -> None:
    if not daily_events:
        return
    event = daily_events[-1]
    target_is_profitable = (event.level_price > setup["entry"] if setup["side"] == "buy"
                            else event.level_price < setup["entry"])
    if event.direction != setup["daily_dir"] or not target_is_profitable:
        return
    setup["tp"] = round(event.level_price, 5)
    setup["tp_pips"] = round(abs(setup["entry"] - setup["tp"]) / pip, 1)
    setup["tp_note"] = "TP at aligned daily storyline level"
    risk = abs(setup["entry"] - setup["sl"])
    setup["rr"] = round(abs(setup["entry"] - setup["tp"]) / risk, 2)


def _store_events(session, symbol, events, bars, backfill) -> list[Message]:
    msgs = []
    have = {(r.tf, r.direction, r.trigger_t) for r in session.execute(
        select(StorylineEventRow).where(StorylineEventRow.symbol == symbol)).scalars()}
    for tf, evs in events.items():
        lower = LOWER_TF[tf]
        newest_lower = bars[lower][-1].t if bars[lower] else 0
        for e in evs:
            if (tf, e.direction, e.trigger_t) in have:
                continue
            session.add(StorylineEventRow(symbol=symbol, tf=tf, direction=e.direction, trigger_t=e.trigger_t,
                                          effective_t=e.effective_t, candle_t=e.candle_t,
                                          level_price=e.level_price, strength=e.strength))
            fresh = e is evs[-1] and e.trigger_t >= newest_lower - 2 * TF_SECONDS[lower]
            if fresh and not backfill:
                msgs.append(storyline_msg(symbol, e, alignment_text(events)))
    session.flush()
    return msgs


def _update_setups(session, symbol, h1: list[Bar], cfg) -> list[Message]:
    msgs = []
    rows = session.execute(select(SetupRow).where(SetupRow.symbol == symbol,
                                                  SetupRow.status.in_(("armed", "touched")))).scalars().all()
    for row in rows:
        sell = row.side == "sell"
        window_start = row.h4_t + 4 * 3600
        if row.status == "armed":
            for b in h1:
                if b.t < window_start:
                    continue
                if b.t >= row.expiry_t:
                    row.status, row.closed_t = "expired", row.expiry_t
                    if cfg.notify_expired:
                        msgs.append(status_msg(symbol, row, "expired"))
                    break
                if (b.h >= row.entry) if sell else (b.l <= row.entry):
                    row.status, row.touched_t = "touched", b.t
                    msgs.append(status_msg(symbol, row, "touched", "Check your order / manage the trade."))
                    break
        if row.status == "touched":
            for b in h1:
                if b.t <= (row.touched_t or 0):
                    continue
                sl_hit = (b.h >= row.sl) if sell else (b.l <= row.sl)
                tp_hit = (b.l <= row.tp) if sell else (b.h >= row.tp)
                if sl_hit:  # conservative when both hit inside one bar
                    row.status, row.closed_t = "sl", b.t
                    _record_setup_result(row, row.sl)
                    break
                if tp_hit:
                    row.status, row.closed_t = "tp", b.t
                    _record_setup_result(row, row.tp)
                    break
                distance = abs(row.tp - row.entry)
                if distance == 0:
                    continue
                progress = ((row.entry - b.l) if sell else (b.h - row.entry)) / distance
                if row.sl_stage < 1 and progress >= 0.5:
                    row.sl_stage = 1
                    row.sl = row.entry
                    msgs.append(sl_update_msg(symbol, row, 1, row.sl, 50))
                if row.sl_stage < 2 and progress >= 0.75:
                    row.sl_stage = 2
                    row.sl = row.entry - distance * 0.25 if sell else row.entry + distance * 0.25
                    row.sl = round(row.sl, 5)
                    msgs.append(sl_update_msg(symbol, row, 2, row.sl, 75))
    return msgs


def _record_setup_result(row: SetupRow, result_price: float) -> None:
    row.result_price = result_price
    if row.initial_sl is None:
        return
    initial_risk = abs(row.entry - row.initial_sl)
    if initial_risk == 0:
        return
    signed_move = result_price - row.entry if row.side == "buy" else row.entry - result_price
    row.result_r = round(signed_move / initial_risk, 4)


# ---------------------------------------------------------------- deals (rule-adherence warnings)
def ingest_deals(session, p, cfg) -> tuple[dict, list[Message]]:
    new = []
    for d in p.deals:
        if session.get(DealRow, d.ticket) is None:
            session.add(DealRow(ticket=d.ticket, t=d.time, symbol=d.symbol, type=d.type, entry=d.entry,
                                volume=d.volume, price=d.price, profit=d.profit, magic=d.magic,
                                position_id=d.position_id))
            new.append(d)
    session.commit()
    recent = [d for d in new if 0 <= p.server_time - d.time <= 12 * 3600]
    msgs: list[Message] = _closed_trade_messages(session, recent)
    if recent:
        day = (p.server_time // 86400) * 86400
        n_in = len(session.execute(select(DealRow.ticket).where(DealRow.entry == "in", DealRow.t >= day)).all())
        if n_in >= cfg.max_trades_per_day:
            msgs.append(warning_msg(f"warn_trades:{day}:{n_in}",
                                    f"Trade limit: {n_in} trades today (course max {cfg.max_trades_per_day})",
                                    f"You have opened {n_in} trades today. The course rule is a maximum of "
                                    f"{cfg.max_trades_per_day} per day. Stop trading for today."))
        closed = session.execute(select(DealRow).where(DealRow.entry.in_(("out", "inout")))
                                 .order_by(DealRow.t.desc(), DealRow.ticket.desc()).limit(10)).scalars().all()
        streak = 0
        for d in closed:
            if d.profit < 0:
                streak += 1
            else:
                break
        if streak >= cfg.max_consecutive_losses:
            msgs.append(warning_msg(f"warn_losses:{day}:{closed[0].ticket}",
                                    f"{streak} losses in a row - stop for today",
                                    f"{streak} consecutive losing trades. The course rule is to stop for the day "
                                    f"after {cfg.max_consecutive_losses} losses."))
    msgs = _record(session, msgs, cfg)
    session.commit()
    return {"stored": len(new)}, msgs


def _closed_trade_messages(session, deals) -> list[Message]:
    msgs = []
    completed_positions = set()
    for deal in deals:
        if deal.entry not in ("out", "inout"):
            continue
        position_id = deal.position_id
        if not position_id:
            side = "buy" if deal.type == "sell" else "sell"
            msgs.append(trade_closed_msg(deal, side, round(deal.profit, 2), 0))
            continue
        if position_id in completed_positions:
            continue
        rows = session.execute(select(DealRow).where(DealRow.position_id == position_id)
                               .order_by(DealRow.t, DealRow.ticket)).scalars().all()
        entries = [row for row in rows if row.entry == "in"]
        exits = [row for row in rows if row.entry in ("out", "inout")]
        if deal.entry != "inout" and entries and (sum(row.volume for row in exits) + 1e-8
                                                   < sum(row.volume for row in entries)):
            continue
        final_exit = exits[-1]
        opening = next((row for row in entries if row.type in ("buy", "sell")), None)
        side = opening.type if opening else ("buy" if final_exit.type == "sell" else "sell")
        net_profit = round(sum(row.profit for row in rows), 2)
        msgs.append(trade_closed_msg(final_exit, side, net_profit, position_id))
        completed_positions.add(position_id)
    return msgs


# ---------------------------------------------------------------- kill-zone reminders
def killzone_tick(session, cfg, now_utc: datetime | None = None) -> list[Message]:
    now_utc = now_utc or datetime.now(timezone.utc)
    msgs: list[Message] = []
    symbols = [r.symbol for r in session.execute(select(SymbolMeta)).scalars()]
    for label, tz, hh, mm in KILLZONES:
        local = now_utc.astimezone(ZoneInfo(tz))
        if local.weekday() >= 5:
            continue
        start = local.replace(hour=hh, minute=mm, second=0, microsecond=0)
        if not (0 <= (local - start).total_seconds() < 180):
            continue
        for sym in symbols:
            snap = snapshot(session, sym, cfg)
            title = f"{label} starting - {sym}"
            body = "\n".join(snap["guidance"])
            msgs.append(brief_msg(sym, snap, f"kz:{label}:{local.date()}:{sym}", kind="killzone",
                                  heading=title))
            trigger_rules(
                session, symbol=sym, kind="killzone_open",
                event_key=f"{label}:{local.date()}:{sym}", title=title, body=body, cfg=cfg,
                now=now_utc,
            )
    msgs = _record(session, msgs, cfg)
    session.commit()
    return msgs
