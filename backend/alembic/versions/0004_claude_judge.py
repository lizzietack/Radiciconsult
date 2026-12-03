"""Claude judge verdicts (append-only)

Revision ID: 0004
Revises: 0003
Create Date: 2026-12-03
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "judge_verdicts",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("instrument", sa.String(16), nullable=False, index=True),
        sa.Column(
            "snapshot_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("market_snapshots.id"),
            nullable=False,
        ),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("direction", sa.String(16), nullable=False),
        sa.Column("confidence", sa.Integer, nullable=True),
        sa.Column("verdict", postgresql.JSONB, nullable=False, server_default="{}"),
        sa.Column("requested_model", sa.String(64), nullable=False),
        sa.Column("served_model", sa.String(64), nullable=True),
        sa.Column("effort", sa.String(16), nullable=False),
        sa.Column("usage", postgresql.JSONB, nullable=False, server_default="{}"),
        sa.Column("request_id", sa.String(128), nullable=True),
        sa.Column("error", sa.Text, nullable=True),
        sa.CheckConstraint(
            "direction in ('BULLISH','BEARISH','NEUTRAL','NO_TRADE')", name="ck_judge_direction"
        ),
        sa.CheckConstraint("confidence is null or confidence between 0 and 100", name="ck_judge_confidence"),
    )
    op.create_index("ix_judge_verdicts_instrument_created", "judge_verdicts", ["instrument", "created_at"])
    op.execute(
        "CREATE TRIGGER judge_verdicts_append_only BEFORE UPDATE OR DELETE ON judge_verdicts "
        "FOR EACH ROW EXECUTE FUNCTION forbid_mutation();"
    )


def downgrade() -> None:
    op.execute("DROP TRIGGER IF EXISTS judge_verdicts_append_only ON judge_verdicts")
    op.drop_table("judge_verdicts")
