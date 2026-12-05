"""Paper trading rows. Kept apart from the AI recommendations (consensus_reports): a recommendation says what
the team thinks; an order and a position say what the simulated account actually did."""

import uuid
from datetime import datetime
from decimal import Decimal

from sqlalchemy import DateTime, Float, ForeignKey, Numeric, String, Text, func
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base

NUM = Numeric(14, 4)  # money
PX = Numeric(24, 8)  # prices and sizes (migration 0014): forex needs 5 decimals, small crypto sizes more


class PaperAccountRow(Base):
    __tablename__ = "paper_accounts"
    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    name: Mapped[str] = mapped_column(String(64), unique=True)
    starting_balance: Mapped[Decimal] = mapped_column(NUM)
    currency: Mapped[str] = mapped_column(String(3), default="USD")
    assumptions: Mapped[dict] = mapped_column(JSONB, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class PaperOrderRow(Base):
    __tablename__ = "paper_orders"
    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    account_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("paper_accounts.id"))
    consensus_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("consensus_reports.id"), nullable=True
    )
    position_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)
    instrument: Mapped[str] = mapped_column(String(16))
    purpose: Mapped[str] = mapped_column(String(8))  # open | close
    side: Mapped[str] = mapped_column(String(4))  # buy | sell
    status: Mapped[str] = mapped_column(String(10))  # pending | filled | cancelled | rejected
    reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    requested_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    plan: Mapped[dict] = mapped_column(JSONB, default=dict)
    qty: Mapped[Decimal | None] = mapped_column(PX, nullable=True)
    filled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    fill_price: Mapped[Decimal | None] = mapped_column(PX, nullable=True)
    fill_mid: Mapped[Decimal | None] = mapped_column(PX, nullable=True)
    spread_cost: Mapped[Decimal | None] = mapped_column(PX, nullable=True)
    slippage: Mapped[Decimal | None] = mapped_column(PX, nullable=True)
    price_source: Mapped[str | None] = mapped_column(String(16), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class PaperPositionRow(Base):
    __tablename__ = "paper_positions"
    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    account_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("paper_accounts.id"))
    entry_order_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("paper_orders.id"))
    consensus_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("consensus_reports.id"), nullable=True
    )
    instrument: Mapped[str] = mapped_column(String(16))
    side: Mapped[str] = mapped_column(String(5))  # long | short
    qty: Mapped[Decimal] = mapped_column(PX)
    entry_price: Mapped[Decimal] = mapped_column(PX)
    entry_mid: Mapped[Decimal] = mapped_column(PX)
    stop: Mapped[Decimal] = mapped_column(PX)
    target: Mapped[Decimal | None] = mapped_column(PX, nullable=True)
    planned_rr: Mapped[float | None] = mapped_column(Float, nullable=True)
    rr_at_fill: Mapped[float | None] = mapped_column(Float, nullable=True)
    risk_usd: Mapped[Decimal] = mapped_column(NUM)
    opened_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    max_hold_until: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    status: Mapped[str] = mapped_column(String(6))  # open | closed
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    exit_price: Mapped[Decimal | None] = mapped_column(PX, nullable=True)
    exit_mid: Mapped[Decimal | None] = mapped_column(PX, nullable=True)
    exit_reason: Mapped[str | None] = mapped_column(String(16), nullable=True)
    gross_pnl: Mapped[Decimal | None] = mapped_column(NUM, nullable=True)
    execution_cost: Mapped[Decimal | None] = mapped_column(NUM, nullable=True)
    commission: Mapped[Decimal | None] = mapped_column(NUM, nullable=True)
    swap: Mapped[Decimal | None] = mapped_column(NUM, nullable=True)
    net_pnl: Mapped[Decimal | None] = mapped_column(NUM, nullable=True)
    r_multiple: Mapped[float | None] = mapped_column(Float, nullable=True)
    assumptions: Mapped[dict] = mapped_column(JSONB, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )
