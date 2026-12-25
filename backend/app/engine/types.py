"""Core types and timeframe helpers (all times are MT5 *server* epoch seconds)."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone

TF_SECONDS = {"H1": 3600, "H4": 14400, "D1": 86400, "W1": 604800, "MN1": 2678400}
# The course's "one timeframe lower" rule: the lower TF gives the structure break.
LOWER_TF = {"MN1": "W1", "W1": "D1", "D1": "H4"}
ALL_TFS = ["H1", "H4", "D1", "W1", "MN1"]


@dataclass(slots=True)
class Bar:
    t: int
    o: float
    h: float
    l: float
    c: float

    @property
    def bull(self) -> bool:
        return self.c > self.o

    @property
    def bear(self) -> bool:
        return self.c < self.o


def candle_end(tf: str, t: int, next_t: int | None = None) -> int:
    """Close time of the candle that opened at t."""
    if tf == "MN1":
        d = datetime.fromtimestamp(t, tz=timezone.utc)
        y, m = (d.year + 1, 1) if d.month == 12 else (d.year, d.month + 1)
        expected_end = int(datetime(y, m, 1, tzinfo=timezone.utc).timestamp())
    else:
        expected_end = t + TF_SECONDS[tf]
    if next_t is not None and t < next_t < expected_end:
        return next_t
    return expected_end


def fmt_server(t: int | None) -> str:
    if not t:
        return "-"
    return datetime.fromtimestamp(t, tz=timezone.utc).strftime("%Y-%m-%d %H:%M")
