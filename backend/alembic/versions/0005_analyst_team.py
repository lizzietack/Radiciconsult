"""Analyst team: runs, reports (append-only), model usage (append-only); judge verdicts gain run_id

Revision ID: 0005
Revises: 0004
Create Date: 2026-12-03
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None

UUID = postgresql.UUID(as_uuid=True)
JSONB = postgresql.JSONB


def _now():
    return sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False)


def upgrade() -> None:
    op.create_table(
        "analysis_runs",
        sa.Column("id", UUID, primary_key=True),
        sa.Column("instrument", sa.String(16), nullable=False, index=True),
        sa.Column("snapshot_id", UUID, sa.ForeignKey("market_snapshots.id"), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("trigger", sa.String(16), nullable=False),
        sa.Column("config", JSONB, nullable=False, server_default="{}"),
        sa.Column("evidence", JSONB, nullable=False, server_default="{}"),
        sa.Column("risk", JSONB, nullable=False, server_default="{}"),
        sa.Column("tally", JSONB, nullable=False, server_default="{}"),
        sa.Column("judge_verdict_id", UUID, nullable=True),
        sa.Column("error", sa.Text, nullable=True),
        sa.CheckConstraint(
            "status in ('running','completed','degraded','failed','aborted')", name="ck_run_status"
        ),
    )
    op.create_index("ix_analysis_runs_instrument_started", "analysis_runs", ["instrument", "started_at"])

    op.create_table(
        "analyst_reports",
        sa.Column("id", UUID, primary_key=True),
        sa.Column("run_id", UUID, sa.ForeignKey("analysis_runs.id"), nullable=False, index=True),
        sa.Column("role", sa.String(32), nullable=False),
        sa.Column("stage", sa.String(16), nullable=False, server_default="original"),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("bias", sa.String(16), nullable=False),
        sa.Column("confidence", sa.Integer, nullable=True),
        sa.Column("timeframe", sa.String(8), nullable=True),
        sa.Column("horizon", sa.String(16), nullable=True),
        sa.Column("summary", sa.Text, nullable=False, server_default=""),
        sa.Column("supporting_evidence", JSONB, nullable=False, server_default="[]"),
        sa.Column("opposing_evidence", JSONB, nullable=False, server_default="[]"),
        sa.Column("evidence_ids", postgresql.ARRAY(sa.String), nullable=False, server_default="{}"),
        sa.Column("key_levels", JSONB, nullable=False, server_default="[]"),
        sa.Column("expected_conditions", sa.Text, nullable=False, server_default=""),
        sa.Column("invalidation", sa.Text, nullable=False, server_default=""),
        sa.Column("hypotheses", JSONB, nullable=False, server_default="[]"),
        sa.Column("data_sources", JSONB, nullable=False, server_default="[]"),
        sa.Column("extra", JSONB, nullable=False, server_default="{}"),
        sa.Column("model_id", sa.String(64), nullable=True),
        sa.Column("served_model", sa.String(128), nullable=True),
        sa.Column("attempts", sa.Integer, nullable=False, server_default="0"),
        sa.Column("error", sa.Text, nullable=True),
        _now(),
        sa.CheckConstraint("status in ('ok','withdrawn')", name="ck_report_status"),
        sa.CheckConstraint("bias in ('bullish','bearish','neutral','withdrawn')", name="ck_report_bias"),
        sa.CheckConstraint("stage in ('original','revised')", name="ck_report_stage"),
        sa.CheckConstraint("confidence is null or confidence between 0 and 100", name="ck_report_confidence"),
    )

    op.create_table(
        "model_usage",
        sa.Column("id", UUID, primary_key=True),
        sa.Column("run_id", UUID, nullable=True, index=True),
        sa.Column("role", sa.String(32), nullable=False),
        sa.Column("model_id", sa.String(64), nullable=False),
        sa.Column("provider", sa.String(32), nullable=False),
        sa.Column("model", sa.String(128), nullable=False),
        sa.Column("served_model", sa.String(128), nullable=True),
        sa.Column("local", sa.Boolean, nullable=False),
        sa.Column("attempt", sa.Integer, nullable=False, server_default="1"),
        sa.Column("outcome", sa.String(32), nullable=False),
        sa.Column("tokens_in", sa.Integer, nullable=False, server_default="0"),
        sa.Column("tokens_out", sa.Integer, nullable=False, server_default="0"),
        sa.Column("latency_ms", sa.Integer, nullable=True),
        sa.Column("est_cost_usd", sa.Numeric(12, 6), nullable=False, server_default="0"),
        sa.Column("error", sa.Text, nullable=True),
        _now(),
    )
    op.create_index("ix_model_usage_created_at", "model_usage", ["created_at"])

    for t in ("analyst_reports", "model_usage"):
        op.execute(
            f"CREATE TRIGGER {t}_append_only BEFORE UPDATE OR DELETE ON {t} "
            "FOR EACH ROW EXECUTE FUNCTION forbid_mutation();"
        )
    op.add_column("judge_verdicts", sa.Column("run_id", UUID, sa.ForeignKey("analysis_runs.id"), nullable=True))


def downgrade() -> None:
    op.drop_column("judge_verdicts", "run_id")
    for t in ("analyst_reports", "model_usage"):
        op.execute(f"DROP TRIGGER IF EXISTS {t}_append_only ON {t}")
    op.drop_table("model_usage")
    op.drop_table("analyst_reports")
    op.drop_index("ix_analysis_runs_instrument_started", "analysis_runs")
    op.drop_table("analysis_runs")
