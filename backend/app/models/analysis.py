"""Analyst team runs, reports and model usage (Phase 3)."""

import uuid
from datetime import datetime
from decimal import Decimal

from sqlalchemy import ARRAY, Boolean, DateTime, ForeignKey, Integer, Numeric, String, Text, func
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class AnalysisRunRow(Base):
    """One run of the analyst team on one snapshot. Status fields change as the run progresses; the
    evidence catalogue the analysts saw is stored with it so every report can be checked later."""

    __tablename__ = "analysis_runs"
    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    instrument: Mapped[str] = mapped_column(String(16), index=True)
    snapshot_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("market_snapshots.id"))
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # running | completed | degraded (some roles withdrawn) | failed (no usable report) | aborted
    status: Mapped[str] = mapped_column(String(16))
    trigger: Mapped[str] = mapped_column(String(16))  # scheduled | manual
    config: Mapped[dict] = mapped_column(JSONB, default=dict)
    evidence: Mapped[dict] = mapped_column(JSONB, default=dict)
    risk: Mapped[dict] = mapped_column(JSONB, default=dict)
    tally: Mapped[dict] = mapped_column(JSONB, default=dict)
    judge_verdict_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)


class AnalystReportRow(Base):
    """One analyst's structured report (append-only; revisions in Phase 4 are new rows)."""

    __tablename__ = "analyst_reports"
    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    run_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("analysis_runs.id"), index=True)
    role: Mapped[str] = mapped_column(String(32))
    stage: Mapped[str] = mapped_column(String(16), default="original")
    status: Mapped[str] = mapped_column(String(16))  # ok | withdrawn
    bias: Mapped[str] = mapped_column(String(16))  # bullish | bearish | neutral | withdrawn
    confidence: Mapped[int | None] = mapped_column(Integer, nullable=True)
    timeframe: Mapped[str | None] = mapped_column(String(8), nullable=True)
    horizon: Mapped[str | None] = mapped_column(String(16), nullable=True)
    summary: Mapped[str] = mapped_column(Text, default="")
    supporting_evidence: Mapped[list] = mapped_column(JSONB, default=list)
    opposing_evidence: Mapped[list] = mapped_column(JSONB, default=list)
    evidence_ids: Mapped[list[str]] = mapped_column(ARRAY(String), default=list)
    key_levels: Mapped[list] = mapped_column(JSONB, default=list)
    expected_conditions: Mapped[str] = mapped_column(Text, default="")
    invalidation: Mapped[str] = mapped_column(Text, default="")
    hypotheses: Mapped[list] = mapped_column(JSONB, default=list)
    data_sources: Mapped[list] = mapped_column(JSONB, default=list)
    extra: Mapped[dict] = mapped_column(JSONB, default=dict)
    model_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    served_model: Mapped[str | None] = mapped_column(String(128), nullable=True)
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class ModelUsageRow(Base):
    """Every model call attempt: tokens, latency, estimated cost and outcome (append-only)."""

    __tablename__ = "model_usage"
    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    run_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True, index=True)
    role: Mapped[str] = mapped_column(String(32))
    model_id: Mapped[str] = mapped_column(String(64))
    provider: Mapped[str] = mapped_column(String(32))
    model: Mapped[str] = mapped_column(String(128))
    served_model: Mapped[str | None] = mapped_column(String(128), nullable=True)
    local: Mapped[bool] = mapped_column(Boolean)
    attempt: Mapped[int] = mapped_column(Integer, default=1)
    # ok | invalid_output | unavailable | timeout | model_not_found | auth | bad_request | refused | truncated
    outcome: Mapped[str] = mapped_column(String(32))
    tokens_in: Mapped[int] = mapped_column(Integer, default=0)
    tokens_out: Mapped[int] = mapped_column(Integer, default=0)
    latency_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)
    est_cost_usd: Mapped[Decimal] = mapped_column(Numeric(12, 6), default=0)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), index=True
    )
