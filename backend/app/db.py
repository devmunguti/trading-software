from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import (BigInteger, Boolean, DateTime, Float, Integer, String, Text,
                        UniqueConstraint, create_engine, inspect, select)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, sessionmaker

from .config import get_settings


def _norm(url: str) -> str:
    if url.startswith("postgres://"):
        url = "postgresql://" + url[len("postgres://"):]
    if url.startswith("postgresql://"):
        url = "postgresql+psycopg://" + url[len("postgresql://"):]
    return url


def _now() -> datetime:
    return datetime.now(timezone.utc)


class Base(DeclarativeBase):
    pass


class Candle(Base):
    __tablename__ = "candles"
    symbol: Mapped[str] = mapped_column(String(32), primary_key=True)
    tf: Mapped[str] = mapped_column(String(4), primary_key=True)
    t: Mapped[int] = mapped_column(BigInteger, primary_key=True)  # server epoch of bar open
    o: Mapped[float] = mapped_column(Float)
    h: Mapped[float] = mapped_column(Float)
    l: Mapped[float] = mapped_column(Float)
    c: Mapped[float] = mapped_column(Float)
    v: Mapped[int] = mapped_column(BigInteger, default=0)


class SymbolMeta(Base):
    __tablename__ = "symbol_meta"
    symbol: Mapped[str] = mapped_column(String(32), primary_key=True)
    point: Mapped[float] = mapped_column(Float)
    digits: Mapped[int] = mapped_column(Integer)
    pip: Mapped[float] = mapped_column(Float)
    utc_offset: Mapped[int] = mapped_column(Integer, default=0)  # server - UTC, seconds
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class StorylineEventRow(Base):
    __tablename__ = "storyline_events"
    __table_args__ = (UniqueConstraint("symbol", "tf", "direction", "trigger_t"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    symbol: Mapped[str] = mapped_column(String(32))
    tf: Mapped[str] = mapped_column(String(4))
    direction: Mapped[str] = mapped_column(String(8))
    trigger_t: Mapped[int] = mapped_column(BigInteger)
    effective_t: Mapped[int] = mapped_column(BigInteger)
    candle_t: Mapped[int] = mapped_column(BigInteger)
    level_price: Mapped[float] = mapped_column(Float)
    strength: Mapped[str] = mapped_column(String(8))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class SetupRow(Base):
    __tablename__ = "setups"
    __table_args__ = (UniqueConstraint("symbol", "h4_t", "side"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    symbol: Mapped[str] = mapped_column(String(32))
    side: Mapped[str] = mapped_column(String(4))
    h4_t: Mapped[int] = mapped_column(BigInteger)
    entry: Mapped[float] = mapped_column(Float)
    sl: Mapped[float] = mapped_column(Float)
    tp: Mapped[float] = mapped_column(Float)
    rr: Mapped[float] = mapped_column(Float)
    expiry_t: Mapped[int] = mapped_column(BigInteger)
    status: Mapped[str] = mapped_column(String(12), default="armed")  # armed|touched|tp|sl|expired
    touched_t: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    closed_t: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    sl_stage: Mapped[int] = mapped_column(Integer, default=0)
    grade: Mapped[str] = mapped_column(String(2), default="C")
    detail: Mapped[str] = mapped_column(Text, default="{}")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class AlertRow(Base):
    __tablename__ = "alerts"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    key: Mapped[str] = mapped_column(String(200), unique=True)
    kind: Mapped[str] = mapped_column(String(20))
    symbol: Mapped[str] = mapped_column(String(32), default="")
    title: Mapped[str] = mapped_column(String(200))
    body: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class DealRow(Base):
    __tablename__ = "deals"
    ticket: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    t: Mapped[int] = mapped_column(BigInteger)
    symbol: Mapped[str] = mapped_column(String(32))
    type: Mapped[str] = mapped_column(String(8))
    entry: Mapped[str] = mapped_column(String(8))
    volume: Mapped[float] = mapped_column(Float)
    price: Mapped[float] = mapped_column(Float)
    profit: Mapped[float] = mapped_column(Float)
    magic: Mapped[int] = mapped_column(BigInteger, default=0)
    position_id: Mapped[int] = mapped_column(BigInteger, default=0)


_settings = get_settings()
_url = _norm(_settings.database_url)
engine = create_engine(_url, pool_pre_ping=True,
                       connect_args={"check_same_thread": False} if _url.startswith("sqlite") else {})
SessionLocal = sessionmaker(bind=engine, expire_on_commit=False)


def init_db() -> None:
    Base.metadata.create_all(engine)
    additions = {
        "setups": {"sl_stage": "INTEGER NOT NULL DEFAULT 0"},
        "deals": {"position_id": "BIGINT NOT NULL DEFAULT 0"},
    }
    with engine.begin() as connection:
        for table, columns in additions.items():
            existing = {column["name"] for column in inspect(connection).get_columns(table)}
            for name, sql_type in columns.items():
                if name not in existing:
                    connection.exec_driver_sql(f"ALTER TABLE {table} ADD COLUMN {name} {sql_type}")


def upsert_candles(session, rows: list[dict]) -> None:
    if not rows:
        return
    if session.bind.dialect.name == "postgresql":
        from sqlalchemy.dialects.postgresql import insert
    else:
        from sqlalchemy.dialects.sqlite import insert
    stmt = insert(Candle).values(rows)
    stmt = stmt.on_conflict_do_update(
        index_elements=["symbol", "tf", "t"],
        set_={c: stmt.excluded[c] for c in ("o", "h", "l", "c", "v")})
    session.execute(stmt)


def load_bars(session, symbol: str, tf: str, limit: int):
    from .engine.types import Bar
    rows = session.execute(
        select(Candle).where(Candle.symbol == symbol, Candle.tf == tf)
        .order_by(Candle.t.desc()).limit(limit)).scalars().all()
    return [Bar(r.t, r.o, r.h, r.l, r.c) for r in reversed(rows)]
