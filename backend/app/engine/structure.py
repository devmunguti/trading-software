"""Structure breaks ("QM") on closing prices.

Bullish QM: a downtrend (lower swing highs AND lower swing lows) followed by a close
above the most recent swing high. Bearish QM is the mirror image.
"""
from __future__ import annotations

from dataclasses import dataclass

from .types import Bar


@dataclass(slots=True)
class Break:
    t: int            # open time of the bar that closed beyond the swing
    idx: int
    direction: str    # bullish | bearish
    level: float


def find_structure_breaks(bars: list[Bar], n: int = 2, require_trend: bool = True) -> list[Break]:
    closes = [b.c for b in bars]
    sh: list[tuple[int, float]] = []
    sl: list[tuple[int, float]] = []
    broken_sh: set[int] = set()
    broken_sl: set[int] = set()
    out: list[Break] = []
    for j in range(len(bars)):
        i = j - n
        if i >= n:
            win = closes[i - n:i + n + 1]
            c = closes[i]
            if c == max(win) and win.count(c) == 1:
                sh.append((i, c))
            if c == min(win) and win.count(c) == 1:
                sl.append((i, c))
        c = closes[j]
        if sh:
            idx, p = sh[-1]
            if idx not in broken_sh and c > p:
                broken_sh.add(idx)
                ok = (not require_trend) or (
                    len(sh) >= 2 and len(sl) >= 2 and sh[-2][1] > sh[-1][1] and sl[-2][1] > sl[-1][1])
                if ok:
                    out.append(Break(bars[j].t, j, "bullish", p))
        if sl:
            idx, p = sl[-1]
            if idx not in broken_sl and c < p:
                broken_sl.add(idx)
                ok = (not require_trend) or (
                    len(sh) >= 2 and len(sl) >= 2 and sh[-2][1] < sh[-1][1] and sl[-2][1] < sl[-1][1])
                if ok:
                    out.append(Break(bars[j].t, j, "bearish", p))
    return out
