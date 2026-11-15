from __future__ import annotations

import json

from .engine.types import fmt_server
from .notify import Message


def _arrow(d: str | None) -> str:
    return {"bullish": "BULLISH", "bearish": "BEARISH"}.get(d or "", "none")


def storyline_msg(symbol: str, ev, alignment: str) -> Message:
    tf = {"MN1": "Monthly", "W1": "Weekly", "D1": "Daily"}[ev.tf]
    title = f"[{symbol}] {tf} storyline started: {_arrow(ev.direction)}"
    body = (f"{tf} {ev.direction} storyline started.\n"
            f"Rejected {tf} level / storyline TP: {ev.level_price:.5f} ({ev.level_kind})\n"
            f"Structure break one timeframe lower at {fmt_server(ev.trigger_t)} (server time), "
            f"{'same candle' if ev.strength == 'same' else 'next candle'}.\n"
            f"Alignment now: {alignment}\n\n"
            "Remember: the storyline stays active until the OPPOSITE storyline starts.")
    sms = f"{symbol} {tf} storyline {ev.direction.upper()} (lvl {ev.level_price:.2f}). {alignment}"
    return Message(f"story:{symbol}:{ev.tf}:{ev.direction}:{ev.trigger_t}", "storyline", symbol, title, body, sms)


def setup_msg(symbol: str, s: dict, checks: list[str]) -> Message:
    side = s["side"].upper()
    title = f"[{symbol}] {side} limit {s['entry']} (grade {s['grade']}) - confirmation setup"
    body = (f"{side} {symbol} - confirmation setup (H4 rejection + H1 break)\n\n"
            f"Entry (limit): {s['entry']}\nStop loss:    {s['sl']}  ({s['sl_pips']:.0f} pips)\n"
            f"Take profit:  {s['tp']}  ({s['tp_pips']} pips, {s['tp_note']})\nReward:risk:  {s['rr']}\n\n"
            f"Valid until the close of the next H4 candle: {fmt_server(s['expiry_t'])} (server time).\n"
            f"After that, cancel the order.\n\n"
            f"Storylines: daily {s['daily_dir']}, weekly {s['weekly_dir']}\n"
            f"Tags: {', '.join(s['tags']) or 'none'}  (score {s['score']}, grade {s['grade']})\n"
            f"Optional extra: look for a trend line crossing the entry at kill-zone time.\n\n"
            "Why this fired:\n- " + "\n- ".join(checks) + "\n\n"
            "Nearest obstacles:\n" + ("\n".join(f"- {t['name']}: {t['price']} ({t.get('pips', '?')} pips)" for t in s["targets"]) or "- none"))
    sms = (f"{side} {symbol} LIMIT {s['entry']} SL {s['sl']} TP {s['tp']} RR {s['rr']} "
           f"[{s['grade']}] exp {fmt_server(s['expiry_t'])[-5:]}srv")
    return Message(f"setup:{symbol}:{s['h4_t']}:{s['side']}", "setup", symbol, title, body, sms)


def status_msg(symbol: str, row, kind: str, extra: str = "") -> Message:
    verb = {"touched": "entry level touched", "expired": "expired without a fill"}[kind]
    title = f"[{symbol}] {row.side.upper()} setup {verb}"
    body = (f"{row.side.upper()} {symbol} limit {row.entry} (SL {row.sl}, TP {row.tp}) {verb}. {extra}")
    return Message(f"{kind}:{symbol}:{row.id}", kind, symbol, title, body.strip(), f"{symbol} {row.side} {row.entry} {verb}. {extra}".strip())


def sl_update_msg(symbol: str, row, stage: int, stop: float, progress: int) -> Message:
    if stage == 1:
        title = f"[{symbol}] {row.side.upper()} trade reached 50% of TP"
        detail = f"Move the stop loss to break even at {stop:.5f} (entry)."
    else:
        title = f"[{symbol}] {row.side.upper()} trade reached 75% of TP"
        detail = f"Move the stop loss to {stop:.5f}, locking 25% of the entry-to-TP move."
    body = (f"{row.side.upper()} {symbol} has reached {progress}% of its TP distance.\n"
            f"Entry: {row.entry:.5f}\nTake profit: {row.tp:.5f}\n"
            f"New stop-loss point: {stop:.5f}\n{detail}")
    sms = f"{symbol} {row.side.upper()} {progress}% TP: move SL to {stop:.5f}."
    return Message(f"sl-update:{symbol}:{row.id}:{stage}", "sl_update", symbol, title, body, sms)


def trade_closed_msg(deal, side: str, net_profit: float, position_id: int) -> Message:
    if net_profit > 0:
        result = "SUCCESS"
    elif net_profit < 0:
        result = "LOSS"
    else:
        result = "BREAK-EVEN"
    title = f"[{deal.symbol}] Trade closed: {result}"
    reference = position_id or deal.ticket
    body = (f"{side.upper()} {deal.symbol} position {reference} has closed.\n"
            f"Exit price: {deal.price:.5f}\nNet profit/loss: {net_profit:.2f}\n"
            f"Outcome: {result}.")
    sms = f"{deal.symbol} trade closed: {result} ({net_profit:.2f})."
    return Message(f"trade-closed:{position_id}:{deal.ticket}", "closed", deal.symbol, title, body, sms)


def warning_msg(key: str, title: str, body: str) -> Message:
    return Message(key, "warning", "", title, body, title)


def brief_msg(symbol: str, snap: dict, key: str, kind: str = "brief", heading: str | None = None) -> Message:
    st = snap["storylines"]
    lines = [heading or f"{symbol} briefing"]
    for tf, name in (("MN1", "Monthly"), ("W1", "Weekly"), ("D1", "Daily")):
        e = st.get(tf)
        lines.append(f"{name}: {_arrow(e['direction']) if e else 'no storyline'}"
                     + (f" (since {e['since']}, level {e['level']})" if e else ""))
    lines.append(f"Alignment: {snap['alignment']}")
    if snap.get("price") is not None:
        lines.append(f"Current price: {snap['price']:.5f}")
    lines.append(f"Recent storyline bias: {snap.get('recent_bias', 'No storyline bias identified')}")
    lines.append(f"Recent price direction: {snap.get('price_direction', 'not available')}")
    if not st.get("D1"):
        lines.append("No daily storyline identified yet; waiting for a storyline-start notification.")
    lines.append("")
    lines += snap["guidance"]
    lines.append("")
    lv = snap["levels"]
    for tf in ("W1", "D1", "H4"):
        r = ", ".join(f"{x:.2f}" for x in lv.get(tf, {}).get("resistance", [])) or "-"
        s = ", ".join(f"{x:.2f}" for x in lv.get(tf, {}).get("support", [])) or "-"
        lines.append(f"{tf} resistance above: {r} | support below: {s}")
    if snap.get("pd"):
        lines.append(f"Previous day high {snap['pd']['high']:.2f} / low {snap['pd']['low']:.2f}")
    lines += ["", "Checklist: storyline direction? level on a higher TF near price? H4 rejection + H1 break "
              "on the last candle? entry inside the 4h window? SL 20-25 / TP ~100? fixed risk %? "
              "< 3 trades and < 3 losses today? not Asia / news / late Friday?"]
    body = "\n".join(lines)
    d, w = st.get("D1"), st.get("W1")
    sms = f"{symbol}: D {d['direction'] if d else '-'}, W {w['direction'] if w else '-'}. {snap['alignment']}"
    return Message(key, kind, symbol, f"[{symbol}] {heading or 'Daily briefing'}", body, sms[:300])


def dumps(x) -> str:
    return json.dumps(x, default=str)
