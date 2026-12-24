"""Support/resistance levels on CLOSING prices (the course's line-chart levels).

* Resistance ("A"): bullish candle followed by bearish candle -> close of the bullish one.
* Support ("V"): bearish candle followed by bullish candle  -> close of the bearish one.
* Open-close level: two same-colour candles in a row -> close of the first one.
* Flips: a level broken by a close changes role (RBS / SBR).
* Rejection: candle taps the level with its wick and closes back on the original side.
"""
from __future__ import annotations

from dataclasses import dataclass

from .types import Bar


@dataclass(slots=True)
class Level:
    tf: str
    price: float
    kind: str          # original role: resistance | support
    source: str        # av (A/V shape) | oc (open-close)
    idx: int           # index of the candle whose close is the level
    known_idx: int     # first index at which the level exists (idx + 1)
    t: int
    role: str          # current role after flips
    flips: int = 0
    rejections: int = 0
    usable: bool | None = None

    @property
    def strength(self) -> int:
        return self.rejections + self.flips


@dataclass
class StepResult:
    rejections: list  # [(Level, "bullish"|"bearish")]
    breaks: list      # [(Level, "bullish"|"bearish")]


class LevelBook:
    """Incrementally tracks levels while walking forward through bars."""

    def __init__(self, tf: str, sig_window: int = 1, include_oc: bool = True,
                 max_age: int = 300, max_levels: int = 500):
        self.tf = tf
        self.sig_window = max(1, sig_window)
        self.include_oc = include_oc
        self.max_age = max_age
        self.max_levels = max_levels
        self.levels: list[Level] = []

    # -- significance: an A/V level must be the extreme close within +-sig_window bars
    def _eval_sig(self, lv: Level, bars: list[Bar]) -> bool:
        w = self.sig_window
        lo, hi = max(0, lv.idx - w), min(len(bars) - 1, lv.idx + w)
        if lv.kind == "resistance":
            return all(bars[j].c <= lv.price for j in range(lo, hi + 1))
        return all(bars[j].c >= lv.price for j in range(lo, hi + 1))

    def step(self, bars: list[Bar], i: int) -> StepResult:
        b = bars[i]
        rej: list = []
        brk: list = []
        for lv in self.levels:
            if lv.usable is None and lv.idx + self.sig_window <= i - 1:
                lv.usable = self._eval_sig(lv, bars)
            if lv.role == "resistance":
                if b.h >= lv.price and b.c < lv.price:
                    lv.rejections += 1
                    if lv.usable:
                        rej.append((lv, "bearish"))
                elif b.c > lv.price:
                    lv.role = "support"
                    lv.flips += 1
                    brk.append((lv, "bullish"))
            else:
                if b.l <= lv.price and b.c > lv.price:
                    lv.rejections += 1
                    if lv.usable:
                        rej.append((lv, "bullish"))
                elif b.c < lv.price:
                    lv.role = "resistance"
                    lv.flips += 1
                    brk.append((lv, "bearish"))
        if i >= 1:
            self._maybe_add(bars[i - 1], b, i - 1, i)
        cutoff = i - self.max_age
        self.levels = [lv for lv in self.levels if lv.idx >= cutoff][-self.max_levels:]
        return StepResult(rej, brk)

    def _maybe_add(self, a: Bar, b: Bar, idx: int, known: int) -> None:
        if a.bull and b.bear:
            kind, src = "resistance", "av"
        elif a.bear and b.bull:
            kind, src = "support", "av"
        elif a.bull and b.bull:
            kind, src = "support", "oc"
        elif a.bear and b.bear:
            kind, src = "resistance", "oc"
        else:
            return
        lv = Level(self.tf, a.c, kind, src, idx, known, a.t, kind)
        if src == "oc":
            lv.usable = self.include_oc
        elif self.sig_window <= 1:
            lv.usable = True
        self.levels.append(lv)

    def run(self, bars: list[Bar], start: int = 0) -> None:
        for i in range(start, len(bars)):
            self.step(bars, i)

    def active(self, role: str | None = None, usable_only: bool = True) -> list[Level]:
        out = []
        for lv in self.levels:
            if usable_only and not lv.usable:
                continue
            if role and lv.role != role:
                continue
            out.append(lv)
        return out
