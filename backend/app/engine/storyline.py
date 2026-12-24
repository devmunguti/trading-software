"""Storyline detection (Monthly / Weekly / Daily).

A storyline starts when BOTH happen:
  1. a candle of the storyline timeframe rejects one of its own levels
     (taps it and closes back beyond it), and
  2. the timeframe one lower prints a structure break (QM) in the same direction,
     inside that candle ("same") or inside the following candle ("next").
It ends only when the opposite storyline starts.
"""
from __future__ import annotations

import bisect
from dataclasses import dataclass

from .levels import LevelBook
from .structure import Break, find_structure_breaks
from .types import LOWER_TF, TF_SECONDS, Bar, candle_end


@dataclass
class StorylineEvent:
    tf: str
    direction: str       # bullish | bearish
    trigger_t: int       # open time of the lower-TF bar that broke structure
    candle_t: int        # open time of the rejecting candle
    level_price: float
    level_kind: str
    strength: str        # same | next
    effective_t: int     # close time of the breaking bar


def detect_events(tf: str, bars: list[Bar], breaks: list[Break], *, sig_window: int = 2,
                  include_oc: bool = False, allow_next: bool = True) -> list[StorylineEvent]:
    lower = LOWER_TF[tf]
    lower_secs = TF_SECONDS[lower]
    br_sorted = sorted(breaks, key=lambda b: b.t)
    br_times = [b.t for b in br_sorted]
    book = LevelBook(tf, sig_window=sig_window, include_oc=include_oc)
    found: dict[tuple[str, int], StorylineEvent] = {}

    def breaks_in(lo: int, hi: int, direction: str) -> list[Break]:
        a, z = bisect.bisect_left(br_times, lo), bisect.bisect_left(br_times, hi)
        return [b for b in br_sorted[a:z] if b.direction == direction]

    n = len(bars)
    for i in range(n):
        res = book.step(bars, i)
        if not res.rejections:
            continue
        t0 = bars[i].t
        end_i = candle_end(tf, t0, bars[i + 1].t if i + 1 < n else None)
        end_next = candle_end(tf, end_i, bars[i + 2].t if i + 2 < n else None)
        best: dict[str, object] = {}
        for lv, d in res.rejections:
            if d not in best or lv.strength > best[d].strength:  # type: ignore[attr-defined]
                best[d] = lv
        for d, lv in best.items():
            hits = [(b, "same") for b in breaks_in(t0, end_i, d)]
            if allow_next:
                hits += [(b, "next") for b in breaks_in(end_i, end_next, d)]
            for b, strength in hits:
                key = (d, b.t)
                if key in found:
                    continue
                found[key] = StorylineEvent(tf, d, b.t, t0, lv.price, lv.kind, strength,
                                            b.t + lower_secs)
    return sorted(found.values(), key=lambda e: e.trigger_t)


def events_for(tf: str, bars: list[Bar], lower_bars: list[Bar], cfg) -> list[StorylineEvent]:
    breaks = find_structure_breaks(lower_bars, n=cfg.swing_n, require_trend=True)
    return detect_events(tf, bars, breaks, sig_window=cfg.storyline_sig_window,
                         include_oc=cfg.storyline_include_oc, allow_next=cfg.break_window_next)


def current(events: list[StorylineEvent]) -> StorylineEvent | None:
    return events[-1] if events else None
