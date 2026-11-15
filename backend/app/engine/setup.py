"""Confirmation setup detector (run after every H4 close).

1. Daily storyline gives the direction (weekly = context).
2. The H4 candle that just closed rejected an H4 level in that direction.
3. H1 broke structure (or an open-close level) the same way during that H4 candle.
4. The newly created H4 level is refined to an H1 level (<= refine_max_pips) -> limit entry.
5. SL / TP in pips; the idea expires at the close of the NEXT H4 candle.
Signals that form in the Asian session (first two H4 candles of the day) are skipped.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from ..config import KILLZONES
from .levels import LevelBook
from .structure import find_structure_breaks
from .types import Bar


def killzones_in_window(start_utc: datetime, end_utc: datetime) -> list[str]:
    hits = []
    for label, tz, hh, mm in KILLZONES:
        z = ZoneInfo(tz)
        for day in (start_utc.date() - timedelta(days=1), start_utc.date(), end_utc.date()):
            local = datetime(day.year, day.month, day.day, hh, mm, tzinfo=z)
            u = local.astimezone(timezone.utc)
            if start_utc <= u < end_utc and label not in hits:
                hits.append(label)
    return hits


def _atr(bars: list[Bar], n: int = 14) -> float:
    if len(bars) < n + 1:
        return 0.0
    trs = []
    for k in range(len(bars) - n, len(bars)):
        p = bars[k - 1].c
        b = bars[k]
        trs.append(max(b.h - b.l, abs(b.h - p), abs(b.l - p)))
    return sum(trs) / n


def detect_confirmation(*, h4: list[Bar], h1: list[Bar], d1: list[Bar], daily_dir: str | None,
                        weekly_dir: str | None, pip: float, utc_offset: int, cfg):
    checks: list[str] = []
    if len(h4) < 3 or len(h1) < 6 or not d1:
        return None, ["Not enough history yet (need H4, H1 and D1 data)."]
    i = len(h4) - 1
    cb = h4[i]
    last_d1 = d1[-1].t
    day_open = last_d1 + ((cb.t - last_d1) // 86400) * 86400
    asia_end = day_open + cfg.asia_hours * 3600

    if cfg.block_asia_signals and cb.t < asia_end:
        return None, ["Signal candle is inside the Asian session - skipped."]
    if daily_dir is None:
        return None, ["No daily storyline yet."]
    checks.append(f"Daily storyline: {daily_dir}")
    if cfg.weekly_alignment == "strict" and weekly_dir != daily_dir:
        return None, checks + [f"Weekly ({weekly_dir}) does not agree with daily (strict mode)."]

    side = "sell" if daily_dir == "bearish" else "buy"
    want = "bearish" if side == "sell" else "bullish"

    # --- 2. H4 rejection of an H4 level (AV + open-close levels)
    start = max(0, i - cfg.h4_lookback)
    book4 = LevelBook("H4", sig_window=1, include_oc=True, max_age=cfg.h4_lookback + 5)
    res = None
    for k in range(start, i + 1):
        res = book4.step(h4, k)
    rejs = [lv for lv, d in (res.rejections if res else []) if d == want]
    if not rejs:
        return None, checks + ["No H4 rejection of an H4 level in the storyline direction on the last candle."]
    rejected = max(rejs, key=lambda lv: (lv.strength, lv.t))
    checks.append(f"H4 rejection at {rejected.price:.2f} ({rejected.source}, strength {rejected.strength})")

    # --- 3. H1 break inside that H4 candle
    h1w = h1[-cfg.h1_lookback:]
    win_lo, win_hi = cb.t, cb.t + 4 * 3600
    breaks = [b for b in find_structure_breaks(h1w, n=cfg.h1_swing_n) if b.direction == want and win_lo <= b.t < win_hi]
    kind_found = "structure break" if breaks else None
    if not breaks:
        book1 = LevelBook("H1", sig_window=1, include_oc=True, max_age=cfg.h1_lookback + 5)
        oc = []
        for k in range(len(h1w)):
            r1 = book1.step(h1w, k)
            if win_lo <= h1w[k].t < win_hi:
                oc += [lv for lv, d in r1.breaks if d == want and lv.source == "oc"]
        if oc:
            kind_found = "open-close break"
    if not kind_found:
        return None, checks + ["No H1 structure / open-close break in the signal direction inside that H4 candle."]
    checks.append(f"H1 {kind_found} confirmed")

    # --- 4. newly created H4 level -> refine on H1
    ref = h1[-1].c
    new_role = "resistance" if side == "sell" else "support"
    new_lvls = [lv for lv in book4.levels if lv.known_idx == i and lv.kind == new_role]
    right_side = (lambda p: p > ref) if side == "sell" else (lambda p: p < ref)
    base = None
    base_src = ""
    for lv in sorted(new_lvls, key=lambda x: -x.price if side == "sell" else x.price):
        if right_side(lv.price):
            base, base_src = lv.price, "new H4 level"
            break
    if base is None and right_side(rejected.price):
        base, base_src = rejected.price, "rejected H4 level"
    if base is None:
        return None, checks + ["Price is already beyond every candidate entry level - nothing to place a limit on."]

    book1b = LevelBook("H1", sig_window=1, include_oc=True, max_age=cfg.h1_lookback + 5)
    book1b.run(h1w)
    span = cfg.refine_max_pips * pip
    cands = []
    for lv in book1b.active(role=new_role):
        if side == "sell" and base <= lv.price <= base + span and lv.price > ref:
            cands.append(lv)
        if side == "buy" and base - span <= lv.price <= base and lv.price < ref:
            cands.append(lv)
    if cands:
        pick = max(cands, key=lambda lv: (lv.strength, -abs(lv.price - base)))
        entry, entry_src = pick.price, "refined H1 level"
    else:
        entry, entry_src = base, base_src
    checks.append(f"Entry {entry:.2f} from {entry_src} (base {base:.2f}, {base_src})")

    # --- 5. SL / TP and nearest obstacles
    sl_p = cfg.sl_pips
    if cfg.volatile_atr_pips > 0 and _atr(h1) / pip >= cfg.volatile_atr_pips:
        sl_p = cfg.sl_pips_volatile
    sgn = 1 if side == "sell" else -1
    sl = entry + sgn * sl_p * pip
    tp_default = entry - sgn * cfg.tp_pips * pip

    targets: list[dict] = []
    asia = [b for b in h4 if day_open <= b.t < asia_end]
    if asia:
        targets.append({"name": "Asian low" if side == "sell" else "Asian high",
                        "price": min(b.l for b in asia) if side == "sell" else max(b.h for b in asia)})
    prev = d1[-1]
    targets.append({"name": "Previous day low" if side == "sell" else "Previous day high",
                    "price": prev.l if side == "sell" else prev.h})
    opp_role = "support" if side == "sell" else "resistance"
    opp = [lv for lv in book4.active(role=opp_role) if (lv.price < entry if side == "sell" else lv.price > entry)]
    if opp:
        near = max(opp, key=lambda lv: lv.price) if side == "sell" else min(opp, key=lambda lv: lv.price)
        targets.append({"name": f"Next H4 {opp_role}", "price": near.price})
    ahead = [t for t in targets if (t["price"] < entry if side == "sell" else t["price"] > entry)]
    for t in ahead:
        t["pips"] = round(abs(entry - t["price"]) / pip, 1)
    min_dist = cfg.min_rr_closer_target * sl_p * pip
    valid = [t for t in ahead if abs(entry - t["price"]) >= min_dist and abs(entry - t["price"]) < cfg.tp_pips * pip]
    if valid:
        nearest = min(valid, key=lambda t: abs(entry - t["price"]))
        tp, tp_note = nearest["price"], f"TP at {nearest['name']}"
    else:
        tp, tp_note = tp_default, f"TP {cfg.tp_pips:.0f} pips"
    rr = abs(entry - tp) / abs(sl - entry)

    # --- tags / quality score (heuristic, NOT from the course)
    tags: list[str] = []
    score = 0
    if weekly_dir == daily_dir:
        tags.append("weekly aligned"); score += 2
    elif weekly_dir:
        tags.append(f"pullback vs weekly {weekly_dir}")
    d1book = LevelBook("D1", sig_window=1, include_oc=True)
    d1book.run(d1[-300:])
    if any(abs(lv.price - base) <= cfg.d1_overlap_pips * pip for lv in d1book.active(role=new_role)):
        tags.append("D1 level overlap"); score += 2
    liq = []
    if asia:
        liq.append(max(b.h for b in asia) if side == "sell" else min(b.l for b in asia))
    liq.append(prev.h if side == "sell" else prev.l)
    lp = cfg.liquidity_pips * pip
    if any((0 <= entry - x <= lp) if side == "sell" else (0 <= x - entry <= lp) for x in liq):
        tags.append("liquidity just beyond level"); score += 1
    h4_close = cb.t + 4 * 3600
    expiry = h4_close + 4 * 3600
    w_lo = datetime.fromtimestamp(h4_close - utc_offset, tz=timezone.utc)
    kz = killzones_in_window(w_lo, w_lo + timedelta(hours=4))
    if kz:
        tags.append("window overlaps " + ", ".join(kz)); score += 1
    if rejected.strength >= 2:
        tags.append("rejected level is proven"); score += 1
    grade = "A" if score >= 5 else "B" if score >= 3 else "C"

    setup = {
        "side": side, "entry": round(entry, 5), "sl": round(sl, 5), "tp": round(tp, 5),
        "rr": round(rr, 2), "sl_pips": sl_p, "tp_pips": round(abs(entry - tp) / pip, 1),
        "tp_note": tp_note, "h4_t": cb.t, "expiry_t": expiry,
        "rejected_level": round(rejected.price, 5), "base_level": round(base, 5),
        "base_source": base_src, "entry_source": entry_src, "h1_confirmation": kind_found,
        "targets": ahead, "tags": tags, "score": score, "grade": grade,
        "weekly_dir": weekly_dir, "daily_dir": daily_dir,
    }
    return setup, checks
