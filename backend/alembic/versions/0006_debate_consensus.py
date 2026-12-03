"""Debate messages, votes and consensus reports (all append-only). The risk veto is enforced here too:
a consensus row cannot be an approved trade while it carries a veto reason.

Revision ID: 0006
Revises: 0005
Create Date: 2026-12-03
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0006"
down_revision = "0005"
branch_labels = None
depends_on = None

UUID = postgresql.UUID(as_uuid=True)
JSONB = postgresql.JSONB
DECISIONS = "('STRONG_BUY','BUY','NEUTRAL_WAIT','SELL','STRONG_SELL','NO_TRADE')"
TABLES = ("debate_messages", "votes", "consensus_reports")


def _now():
    return sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False)


def upgrade() -> None:
    op.add_column("analysis_runs", sa.Column("debate", JSONB, nullable=False, server_default="{}"))

    op.create_table(
        "debate_messages",
        sa.Column("id", UUID, primary_key=True),
        sa.Column("run_id", UUID, sa.ForeignKey("analysis_runs.id"), nullable=False, index=True),
        sa.Column("round", sa.Integer, nullable=False),
        sa.Column("seq", sa.Integer, nullable=False),
        sa.Column("speaker_role", sa.String(32), nullable=False),
        sa.Column("target_role", sa.String(32), nullable=False),
        sa.Column("stance", sa.String(16), nullable=False),
        sa.Column("claim", sa.Text, nullable=False),
        sa.Column("evidence_ids", postgresql.ARRAY(sa.String), nullable=False, server_default="{}"),
        sa.Column("model_id", sa.String(64), nullable=True),
        sa.Column("served_model", sa.String(128), nullable=True),
        _now(),
        sa.CheckConstraint(
            "stance in ('challenge','rebuttal','concession','support')", name="ck_debate_stance"
        ),
        sa.CheckConstraint("speaker_role <> target_role", name="ck_debate_not_self"),
        sa.UniqueConstraint("run_id", "seq", name="uq_debate_seq"),
    )

    op.create_table(
        "consensus_reports",
        sa.Column("id", UUID, primary_key=True),
        sa.Column("run_id", UUID, sa.ForeignKey("analysis_runs.id"), nullable=False, unique=True),
        sa.Column("instrument", sa.String(16), nullable=False),
        sa.Column("decision", sa.String(16), nullable=False),
        sa.Column("pre_veto_decision", sa.String(16), nullable=False),
        sa.Column("vote_decision", sa.String(16), nullable=True),
        sa.Column("judge_direction", sa.String(16), nullable=True),
        sa.Column("judge_confidence", sa.Integer, nullable=True),
        sa.Column("bullish_pct", sa.Float, nullable=False, server_default="0"),
        sa.Column("bearish_pct", sa.Float, nullable=False, server_default="0"),
        sa.Column("neutral_pct", sa.Float, nullable=False, server_default="0"),
        sa.Column("voters", sa.Integer, nullable=False, server_default="0"),
        sa.Column("withdrawn", sa.Integer, nullable=False, server_default="0"),
        sa.Column("weighted_score", sa.Float, nullable=True),
        sa.Column("weighted_confidence", sa.Float, nullable=True),
        sa.Column("disagreement", sa.Float, nullable=True),
        sa.Column("risk_status", sa.String(16), nullable=False),
        sa.Column("approved", sa.Boolean, nullable=False, server_default=sa.false()),
        sa.Column("veto_reasons", JSONB, nullable=False, server_default="[]"),
        sa.Column("no_trade_reasons", JSONB, nullable=False, server_default="[]"),
        sa.Column("trade_plan", JSONB, nullable=True),
        sa.Column("reasoning", JSONB, nullable=False, server_default="[]"),
        sa.Column("inputs", JSONB, nullable=False, server_default="{}"),
        _now(),
        sa.CheckConstraint(f"decision in {DECISIONS}", name="ck_consensus_decision"),
        sa.CheckConstraint(f"pre_veto_decision in {DECISIONS}", name="ck_consensus_pre_veto"),
        sa.CheckConstraint("risk_status in ('approved','vetoed','not_applicable')", name="ck_consensus_risk"),
        # The veto is enforced in the database, not only in code:
        sa.CheckConstraint(
            "jsonb_array_length(veto_reasons) = 0 or (decision = 'NO_TRADE' and not approved)",
            name="ck_consensus_veto_blocks",
        ),
        sa.CheckConstraint(
            "not approved or (decision in ('STRONG_BUY','BUY','SELL','STRONG_SELL') "
            "and jsonb_array_length(veto_reasons) = 0 and jsonb_array_length(no_trade_reasons) = 0 "
            "and trade_plan is not null and risk_status = 'approved')",
            name="ck_consensus_approved",
        ),
    )
    op.create_index("ix_consensus_instrument_created", "consensus_reports", ["instrument", "created_at"])

    op.create_table(
        "votes",
        sa.Column("id", UUID, primary_key=True),
        sa.Column("run_id", UUID, sa.ForeignKey("analysis_runs.id"), nullable=False, index=True),
        sa.Column("consensus_id", UUID, sa.ForeignKey("consensus_reports.id"), nullable=False, index=True),
        sa.Column("role", sa.String(32), nullable=False),
        sa.Column("report_id", UUID, sa.ForeignKey("analyst_reports.id"), nullable=True),
        sa.Column("stage", sa.String(16), nullable=False),
        sa.Column("original_direction", sa.String(16), nullable=False),
        sa.Column("direction", sa.String(16), nullable=False),
        sa.Column("confidence", sa.Integer, nullable=True),
        sa.Column("components", JSONB, nullable=False, server_default="{}"),
        sa.Column("weight", sa.Float, nullable=False),
        _now(),
        sa.CheckConstraint(
            "direction in ('bullish','bearish','neutral','withdrawn')", name="ck_vote_direction"
        ),
    )

    for t in TABLES:
        op.execute(
            f"CREATE TRIGGER {t}_append_only BEFORE UPDATE OR DELETE ON {t} "
            "FOR EACH ROW EXECUTE FUNCTION forbid_mutation();"
        )


def downgrade() -> None:
    for t in TABLES:
        op.execute(f"DROP TRIGGER IF EXISTS {t}_append_only ON {t}")
    op.drop_table("votes")
    op.drop_index("ix_consensus_instrument_created", "consensus_reports")
    op.drop_table("consensus_reports")
    op.drop_table("debate_messages")
    op.drop_column("analysis_runs", "debate")
