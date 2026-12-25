from __future__ import annotations

from collections.abc import Iterable

from .levels import Level


def target_role(direction: str) -> str:
    if direction == "bullish":
        return "resistance"
    if direction == "bearish":
        return "support"
    raise ValueError(f"Unknown storyline direction: {direction}")


def select_target(levels: Iterable[Level], direction: str, current_price: float,
                  excluded_prices: set[float] | None = None) -> Level | None:
    excluded = excluded_prices or set()
    role = target_role(direction)
    candidates = [
        level for level in levels
        if level.role == role and level.price not in excluded
        and (level.price > current_price if direction == "bullish" else level.price < current_price)
    ]
    if direction == "bullish":
        return min(candidates, key=lambda level: (level.price, -level.strength), default=None)
    return max(candidates, key=lambda level: (level.price, level.strength), default=None)


def target_reached(direction: str, target_price: float | None, high: float, low: float) -> bool:
    if target_price is None:
        return False
    target_role(direction)
    return high >= target_price if direction == "bullish" else low <= target_price


def progress_percent(direction: str, start_price: float | None, target_price: float | None,
                     current_price: float | None) -> float | None:
    if start_price is None or target_price is None or current_price is None:
        return None
    distance = target_price - start_price if direction == "bullish" else start_price - target_price
    if distance <= 0:
        return None
    progress = ((current_price - start_price) if direction == "bullish"
                else (start_price - current_price)) / distance
    return round(min(1.0, max(0.0, progress)) * 100, 1)


def replacement_direction(direction: str, new_direction: str) -> str | None:
    target_role(direction)
    target_role(new_direction)
    return new_direction if direction != new_direction else None
