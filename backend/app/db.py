from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path

from sqlalchemy import (BigInteger, Boolean, DateTime, Float, ForeignKey, Integer, String, Text,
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
    last_live_received_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_quote_received_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class QuoteRow(Base):
    __tablename__ = "quotes"
    symbol: Mapped[str] = mapped_column(String(32), primary_key=True)
    observed_t: Mapped[int] = mapped_column(BigInteger)
    bid: Mapped[float] = mapped_column(Float)
    ask: Mapped[float] = mapped_column(Float)
    utc_offset: Mapped[int] = mapped_column(Integer, default=0)
    received_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class MarketScheduleRow(Base):
    __tablename__ = "market_schedules"
    symbol: Mapped[str] = mapped_column(String(32), primary_key=True)
    timezone: Mapped[str] = mapped_column(String(64))
    weekdays: Mapped[str] = mapped_column(Text)
    open_time: Mapped[str] = mapped_column(String(5))
    close_time: Mapped[str] = mapped_column(String(5))
    holidays: Mapped[str] = mapped_column(Text, default="[]")
    stale_after_minutes: Mapped[int] = mapped_column(Integer, default=120)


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


class StorylineRow(Base):
    __tablename__ = "storylines"
    __table_args__ = (UniqueConstraint("event_id"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    symbol: Mapped[str] = mapped_column(String(32), index=True)
    tf: Mapped[str] = mapped_column(String(4))
    direction: Mapped[str] = mapped_column(String(8))
    event_id: Mapped[int] = mapped_column(ForeignKey("storyline_events.id", ondelete="CASCADE"))
    start_t: Mapped[int] = mapped_column(BigInteger)
    start_level: Mapped[float] = mapped_column(Float)
    start_price: Mapped[float | None] = mapped_column(Float, nullable=True)
    ended_t: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    replacement_direction: Mapped[str | None] = mapped_column(String(8), nullable=True)
    last_evaluated_t: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class StorylineTargetRow(Base):
    __tablename__ = "storyline_targets"
    __table_args__ = (UniqueConstraint("storyline_id", "sequence"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    storyline_id: Mapped[int] = mapped_column(ForeignKey("storylines.id", ondelete="CASCADE"), index=True)
    sequence: Mapped[int] = mapped_column(Integer)
    price: Mapped[float | None] = mapped_column(Float, nullable=True)
    status: Mapped[str] = mapped_column(String(12))
    selected_t: Mapped[int] = mapped_column(BigInteger)
    reached_t: Mapped[int | None] = mapped_column(BigInteger, nullable=True)


class SetupRow(Base):
    __tablename__ = "setups"
    __table_args__ = (UniqueConstraint("symbol", "h4_t", "side"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    symbol: Mapped[str] = mapped_column(String(32))
    side: Mapped[str] = mapped_column(String(4))
    h4_t: Mapped[int] = mapped_column(BigInteger)
    entry: Mapped[float] = mapped_column(Float)
    sl: Mapped[float] = mapped_column(Float)
    initial_sl: Mapped[float | None] = mapped_column(Float, nullable=True)
    tp: Mapped[float] = mapped_column(Float)
    rr: Mapped[float] = mapped_column(Float)
    expiry_t: Mapped[int] = mapped_column(BigInteger)
    status: Mapped[str] = mapped_column(String(12), default="armed")  # armed|touched|tp|sl|expired
    touched_t: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    closed_t: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    result_price: Mapped[float | None] = mapped_column(Float, nullable=True)
    result_r: Mapped[float | None] = mapped_column(Float, nullable=True)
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


class AlertDeliveryRow(Base):
    __tablename__ = "alert_deliveries"
    __table_args__ = (UniqueConstraint("alert_id", "channel"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    alert_id: Mapped[int] = mapped_column(ForeignKey("alerts.id", ondelete="CASCADE"), index=True)
    owner_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    channel: Mapped[str] = mapped_column(String(16))
    payload: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(16), default="pending")
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    next_attempt_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class AlertRuleRow(Base):
    __tablename__ = "alert_rules"
    __table_args__ = (UniqueConstraint("owner_id", "symbol", "kind"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    owner_id: Mapped[int] = mapped_column(ForeignKey("web_users.id", ondelete="CASCADE"), index=True)
    symbol: Mapped[str] = mapped_column(String(32))
    kind: Mapped[str] = mapped_column(String(24))
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    channels: Mapped[str] = mapped_column(Text)
    threshold_pips: Mapped[float | None] = mapped_column(Float, nullable=True)
    minimum_grade: Mapped[str | None] = mapped_column(String(4), nullable=True)
    quiet_start: Mapped[str | None] = mapped_column(String(5), nullable=True)
    quiet_end: Mapped[str | None] = mapped_column(String(5), nullable=True)
    timezone: Mapped[str] = mapped_column(String(64), default="UTC")
    cooldown_minutes: Mapped[int] = mapped_column(Integer, default=60)
    cooldown_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class PushSubscriptionRow(Base):
    __tablename__ = "push_subscriptions"
    __table_args__ = (UniqueConstraint("endpoint"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    owner_id: Mapped[int] = mapped_column(ForeignKey("web_users.id", ondelete="CASCADE"), index=True)
    endpoint: Mapped[str] = mapped_column(Text)
    p256dh: Mapped[str] = mapped_column(String(200))
    auth: Mapped[str] = mapped_column(String(100))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    last_used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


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


class WebUser(Base):
    __tablename__ = "web_users"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    email: Mapped[str] = mapped_column(String(254), unique=True, index=True)
    password_hash: Mapped[str] = mapped_column(String(200))
    role: Mapped[str] = mapped_column(String(16), default="trader")
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class WebSession(Base):
    __tablename__ = "web_sessions"
    token_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    csrf_hash: Mapped[str] = mapped_column(String(64))
    user_id: Mapped[int] = mapped_column(ForeignKey("web_users.id", ondelete="CASCADE"), index=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class WebLoginAttempt(Base):
    __tablename__ = "web_login_attempts"
    key: Mapped[str] = mapped_column(String(64), primary_key=True)
    failed_attempts: Mapped[int] = mapped_column(Integer, default=0)
    window_started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    blocked_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class DealAssignment(Base):
    __tablename__ = "deal_assignments"
    trade_key: Mapped[str] = mapped_column(String(300), primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("web_users.id", ondelete="CASCADE"), index=True)
    assigned_by: Mapped[int] = mapped_column(ForeignKey("web_users.id"))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, onupdate=_now)


class JournalEntry(Base):
    __tablename__ = "journal_entries"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    owner_id: Mapped[int] = mapped_column(ForeignKey("web_users.id", ondelete="CASCADE"), index=True)
    symbol: Mapped[str] = mapped_column(String(32))
    side: Mapped[str] = mapped_column(String(4))
    opened_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    entry_price: Mapped[float] = mapped_column(Float)
    stop_loss: Mapped[float | None] = mapped_column(Float, nullable=True)
    take_profit: Mapped[float | None] = mapped_column(Float, nullable=True)
    exit_price: Mapped[float | None] = mapped_column(Float, nullable=True)
    profit: Mapped[float | None] = mapped_column(Float, nullable=True)
    notes: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


_settings = get_settings()
_url = _norm(_settings.database_url)
engine = create_engine(_url, pool_pre_ping=True,
                       connect_args={"check_same_thread": False} if _url.startswith("sqlite") else {})
SessionLocal = sessionmaker(bind=engine, expire_on_commit=False)


def init_db(target_engine=engine) -> None:
    from alembic import command
    from alembic.config import Config

    migration_root = Path(__file__).resolve().parents[1]
    config = Config(str(migration_root / "alembic.ini"))
    config.attributes["connection"] = None

    with target_engine.connect() as connection:
        postgres_lock = connection.dialect.name == "postgresql"
        if postgres_lock:
            connection.exec_driver_sql("SELECT pg_advisory_lock(742819364201)")
            connection.commit()

        try:
            tables = set(inspect(connection).get_table_names())
            if "alembic_version" in tables:
                versions = connection.exec_driver_sql("SELECT version_num FROM alembic_version").scalars().all()
            else:
                versions = []
            connection.commit()

            config.attributes["connection"] = connection
            if not versions and "candles" in tables:
                command.stamp(config, "048091960df1")
            command.upgrade(config, "head")
        finally:
            config.attributes["connection"] = None
            if postgres_lock:
                connection.rollback()
                connection.exec_driver_sql("SELECT pg_advisory_unlock(742819364201)")
                connection.commit()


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
