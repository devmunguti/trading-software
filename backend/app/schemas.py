from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field, field_validator


class BarsPayload(BaseModel):
    symbol: str = Field(min_length=1, max_length=32)
    tf: Literal["H1", "H4", "D1", "W1", "MN1"]
    point: float = 0.01
    digits: int = 2
    server_utc_offset: int = 0          # seconds, TimeTradeServer() - TimeGMT()
    backfill: bool = False              # history upload: store only, no alerts
    final: bool = True                  # last chunk of a batch -> run the analysis
    bars: list[list[float]]             # [time, open, high, low, close, volume]

    @field_validator("bars")
    @classmethod
    def _rows(cls, v):
        for r in v:
            if len(r) != 6:
                raise ValueError("each bar must be [t,o,h,l,c,v]")
        return v


class DealIn(BaseModel):
    ticket: int
    time: int
    symbol: str
    type: Literal["buy", "sell"]
    entry: Literal["in", "out", "inout", "other"]
    volume: float = 0
    price: float = 0
    profit: float = 0
    magic: int = 0
    position_id: int = 0


class DealsPayload(BaseModel):
    server_time: int
    server_utc_offset: int = 0
    deals: list[DealIn]
