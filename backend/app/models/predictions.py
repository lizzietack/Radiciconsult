"""Outcomes of judgements checked against the market (append-only: written once, never changed)."""

import uuid
from datetime import datetime
from decimal import Decimal

from sqlalchemy import Boolean, DateTime, Integer, Numeric, String, Text
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base

NUM = Numeric(14, 4)


class PredictionOutcomeRow(Base):
    __tablename__ = "prediction_outcomes"
    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    kind: Mapped[str] = mapped_column(String(8))  # judge | team | analyst
    source_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))  # verdict, consensus or report id
    run_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)
    role: Mapped[str | None] = mapped_column(String(32), nullable=True)
    stage: Mapped[str | None] = mapped_column(String(16), nullable=True)
    instrument: Mapped[str] = mapped_column(String(16))
    direction: Mapped[str] = mapped_column(String(8))  # bullish | bearish | neutral
    confidence: Mapped[int | None] = mapped_column(Integer, nullable=True)
    horizon: Mapped[str] = mapped_column(String(4))  # 4h | 1d | 3d | 1w
    horizon_label: Mapped[str | None] = mapped_column(String(16), nullable=True)  # as the model stated it
    made_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    check_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    status: Mapped[str] = mapped_column(String(12))  # scored | unscorable
    reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    ref_price: Mapped[Decimal | None] = mapped_column(NUM, nullable=True)
    outcome_price: Mapped[Decimal | None] = mapped_column(NUM, nullable=True)
    move: Mapped[Decimal | None] = mapped_column(NUM, nullable=True)
    band: Mapped[Decimal | None] = mapped_column(NUM, nullable=True)
    realized: Mapped[str | None] = mapped_column(String(4), nullable=True)  # up | down | flat
    correct: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    approved: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    plan_side: Mapped[str | None] = mapped_column(String(5), nullable=True)
    stop: Mapped[Decimal | None] = mapped_column(NUM, nullable=True)
    target: Mapped[Decimal | None] = mapped_column(NUM, nullable=True)
    path_hit: Mapped[str | None] = mapped_column(String(8), nullable=True)  # target | stop | neither
    details: Mapped[dict] = mapped_column(JSONB, default=dict)
    scored_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
