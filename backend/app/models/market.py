import uuid
from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import (
    ARRAY,
    Boolean,
    Date,
    DateTime,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base

PRICE = Numeric(20, 8)


class InstrumentRow(Base):
    __tablename__ = "instruments"
    symbol: Mapped[str] = mapped_column(String(16), primary_key=True)
    asset_class: Mapped[str] = mapped_column(String(16))
    display_name: Mapped[str] = mapped_column(String(64))
    pip_size: Mapped[Decimal] = mapped_column(Numeric(12, 8))
    provider_symbols: Mapped[dict] = mapped_column(JSONB, default=dict)


class CandleRow(Base):
    __tablename__ = "candles"
    instrument: Mapped[str] = mapped_column(String(16), primary_key=True)
    timeframe: Mapped[str] = mapped_column(String(4), primary_key=True)
    provider: Mapped[str] = mapped_column(String(32), primary_key=True)
    ts: Mapped[datetime] = mapped_column(DateTime(timezone=True), primary_key=True)
    open: Mapped[Decimal] = mapped_column(PRICE)
    high: Mapped[Decimal] = mapped_column(PRICE)
    low: Mapped[Decimal] = mapped_column(PRICE)
    close: Mapped[Decimal] = mapped_column(PRICE)
    volume: Mapped[int | None] = mapped_column(Integer, nullable=True)
    volume_type: Mapped[str] = mapped_column(String(16), default="tick")
    bid_close: Mapped[Decimal | None] = mapped_column(PRICE, nullable=True)
    ask_close: Mapped[Decimal | None] = mapped_column(PRICE, nullable=True)
    complete: Mapped[bool] = mapped_column(Boolean)
    retrieved_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    validation_status: Mapped[str] = mapped_column(String(16))
    validation_issues: Mapped[list] = mapped_column(JSONB, default=list)


class QuoteRow(Base):
    __tablename__ = "quotes"
    instrument: Mapped[str] = mapped_column(String(16), primary_key=True)
    provider: Mapped[str] = mapped_column(String(32), primary_key=True)
    ts: Mapped[datetime] = mapped_column(DateTime(timezone=True), primary_key=True)
    bid: Mapped[Decimal] = mapped_column(PRICE)
    ask: Mapped[Decimal] = mapped_column(PRICE)
    tradeable: Mapped[bool] = mapped_column(Boolean)
    retrieved_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    validation_status: Mapped[str] = mapped_column(String(16))
    quote_type: Mapped[str] = mapped_column(String(8), default="bid_ask")


class MacroObservationRow(Base):
    __tablename__ = "macro_observations"
    series_id: Mapped[str] = mapped_column(String(32), primary_key=True)
    obs_date: Mapped[date] = mapped_column(Date, primary_key=True)
    provider: Mapped[str] = mapped_column(String(32), primary_key=True)
    value: Mapped[Decimal | None] = mapped_column(Numeric(20, 6), nullable=True)
    realtime_start: Mapped[date | None] = mapped_column(Date, nullable=True)
    retrieved_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class NewsItemRow(Base):
    __tablename__ = "news_items"
    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    provider: Mapped[str] = mapped_column(String(32))
    provider_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    source: Mapped[str] = mapped_column(String(100))
    url: Mapped[str] = mapped_column(Text)
    title: Mapped[str] = mapped_column(Text)
    summary: Mapped[str] = mapped_column(Text, default="")
    category: Mapped[str | None] = mapped_column(String(64), nullable=True)
    published_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    retrieved_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    topics: Mapped[list[str]] = mapped_column(ARRAY(String), default=list)
    relevance: Mapped[int] = mapped_column(Integer, default=0)
    content_hash: Mapped[str] = mapped_column(String(64), unique=True)
    validation_status: Mapped[str] = mapped_column(String(16))
    validation_issues: Mapped[list] = mapped_column(JSONB, default=list)


class EconomicEventRow(Base):
    __tablename__ = "economic_events"
    __table_args__ = (UniqueConstraint("provider", "country", "event", "scheduled_at", name="uq_econ_event"),)
    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    provider: Mapped[str] = mapped_column(String(32))
    country: Mapped[str] = mapped_column(String(8))
    event: Mapped[str] = mapped_column(Text)
    scheduled_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    time_known: Mapped[bool] = mapped_column(Boolean)
    importance: Mapped[str] = mapped_column(String(16))
    actual: Mapped[Decimal | None] = mapped_column(Numeric(20, 6), nullable=True)
    forecast: Mapped[Decimal | None] = mapped_column(Numeric(20, 6), nullable=True)
    previous: Mapped[Decimal | None] = mapped_column(Numeric(20, 6), nullable=True)
    unit: Mapped[str | None] = mapped_column(String(32), nullable=True)
    source_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    retrieved_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class MarketSnapshotRow(Base):
    """Immutable, validated input bundle for an analysis run (append-only)."""

    __tablename__ = "market_snapshots"
    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    instrument: Mapped[str] = mapped_column(String(16), index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    payload: Mapped[dict] = mapped_column(JSONB)
    data_quality: Mapped[dict] = mapped_column(JSONB)
    validation_status: Mapped[str] = mapped_column(String(16))


class JudgeVerdictRow(Base):
    """Claude's final judgement of market direction for one snapshot (append-only)."""

    __tablename__ = "judge_verdicts"
    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    instrument: Mapped[str] = mapped_column(String(16), index=True)
    snapshot_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    run_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)  # analyst run
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    # ok | skipped (inputs failed validation; no API call) | error
    status: Mapped[str] = mapped_column(String(16))
    direction: Mapped[str] = mapped_column(String(16))  # BULLISH | BEARISH | NEUTRAL | NO_TRADE
    confidence: Mapped[int | None] = mapped_column(Integer, nullable=True)
    verdict: Mapped[dict] = mapped_column(JSONB, default=dict)
    requested_model: Mapped[str] = mapped_column(String(64))
    served_model: Mapped[str | None] = mapped_column(String(64), nullable=True)
    effort: Mapped[str] = mapped_column(String(16))
    usage: Mapped[dict] = mapped_column(JSONB, default=dict)
    request_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
