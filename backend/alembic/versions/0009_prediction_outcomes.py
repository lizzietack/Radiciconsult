"""Prediction outcomes: each judgement checked against the market at the end of its horizon (append-only).

Revision ID: 0009
Revises: 0008
Create Date: 2026-12-04
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0009"
down_revision = "0008"
branch_labels = None
depends_on = None

UUID = postgresql.UUID(as_uuid=True)
NUM = sa.Numeric(14, 4)


def upgrade() -> None:
    op.create_table(
        "prediction_outcomes",
        sa.Column("id", UUID, primary_key=True),
        sa.Column("kind", sa.String(8), nullable=False),
        sa.Column("source_id", UUID, nullable=False),
        sa.Column("run_id", UUID, nullable=True),
        sa.Column("role", sa.String(32), nullable=True),
        sa.Column("stage", sa.String(16), nullable=True),
        sa.Column("instrument", sa.String(16), nullable=False),
        sa.Column("direction", sa.String(8), nullable=False),
        sa.Column("confidence", sa.Integer, nullable=True),
        sa.Column("horizon", sa.String(4), nullable=False),
        sa.Column("horizon_label", sa.String(16), nullable=True),
        sa.Column("made_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("check_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("status", sa.String(12), nullable=False),
        sa.Column("reason", sa.Text, nullable=True),
        sa.Column("ref_price", NUM, nullable=True),
        sa.Column("outcome_price", NUM, nullable=True),
        sa.Column("move", NUM, nullable=True),
        sa.Column("band", NUM, nullable=True),
        sa.Column("realized", sa.String(4), nullable=True),
        sa.Column("correct", sa.Boolean, nullable=True),
        sa.Column("approved", sa.Boolean, nullable=True),
        sa.Column("plan_side", sa.String(5), nullable=True),
        sa.Column("stop", NUM, nullable=True),
        sa.Column("target", NUM, nullable=True),
        sa.Column("path_hit", sa.String(8), nullable=True),
        sa.Column("details", postgresql.JSONB, nullable=False, server_default="{}"),
        sa.Column("scored_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("kind in ('judge','team','analyst')", name="ck_pred_kind"),
        sa.CheckConstraint("direction in ('bullish','bearish','neutral')", name="ck_pred_direction"),
        sa.CheckConstraint("horizon in ('4h','1d','3d','1w')", name="ck_pred_horizon"),
        sa.CheckConstraint("status in ('scored','unscorable')", name="ck_pred_status"),
        sa.CheckConstraint(
            "status <> 'scored' or (correct is not null and ref_price is not null and outcome_price is not null "
            "and band is not null and realized in ('up','down','flat'))",
            name="ck_pred_scored",
        ),
        sa.CheckConstraint(
            "status <> 'unscorable' or (reason is not null and correct is null)", name="ck_pred_unscorable"
        ),
        sa.CheckConstraint("check_at > made_at", name="ck_pred_after"),
        # One outcome per judgement.
        sa.UniqueConstraint("kind", "source_id", name="uq_pred_source"),
    )
    op.create_index("ix_pred_instrument_kind", "prediction_outcomes", ["instrument", "kind", "check_at"])
    op.execute(
        "CREATE TRIGGER prediction_outcomes_append_only BEFORE UPDATE OR DELETE ON prediction_outcomes "
        "FOR EACH ROW EXECUTE FUNCTION forbid_mutation();"
    )


def downgrade() -> None:
    op.execute("DROP TRIGGER IF EXISTS prediction_outcomes_append_only ON prediction_outcomes")
    op.drop_index("ix_pred_instrument_kind", "prediction_outcomes")
    op.drop_table("prediction_outcomes")
