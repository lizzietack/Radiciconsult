"""Backtest runs: parameters and results. Finished runs are immutable.

Revision ID: 0012
Revises: 0011
Create Date: 2026-12-05
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0012"
down_revision = "0011"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "backtest_runs",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("kind", sa.String(16), nullable=False),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("params", postgresql.JSONB, nullable=False),
        sa.Column("result", postgresql.JSONB, nullable=True),
        sa.Column("error", sa.Text, nullable=True),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint("kind in ('rules','replay')", name="ck_backtest_kind"),
        sa.CheckConstraint("status in ('queued','running','done','failed')", name="ck_backtest_status"),
        sa.CheckConstraint("status <> 'done' or result is not null", name="ck_backtest_done_has_result"),
    )
    op.create_index("ix_backtest_runs_created", "backtest_runs", ["created_at"])
    op.execute(
        """
        CREATE OR REPLACE FUNCTION backtest_runs_guard() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
          IF TG_OP = 'DELETE' THEN
            RAISE EXCEPTION 'backtest_runs rows cannot be deleted';
          END IF;
          IF OLD.status IN ('done', 'failed') THEN
            RAISE EXCEPTION 'a finished backtest run cannot be changed';
          END IF;
          IF NEW.params IS DISTINCT FROM OLD.params OR NEW.kind IS DISTINCT FROM OLD.kind
             OR NEW.created_at IS DISTINCT FROM OLD.created_at THEN
            RAISE EXCEPTION 'backtest parameters cannot be changed';
          END IF;
          RETURN NEW;
        END $$;
        """
    )
    op.execute(
        "CREATE TRIGGER backtest_runs_guard BEFORE UPDATE OR DELETE ON backtest_runs "
        "FOR EACH ROW EXECUTE FUNCTION backtest_runs_guard();"
    )


def downgrade() -> None:
    op.execute("DROP TRIGGER IF EXISTS backtest_runs_guard ON backtest_runs")
    op.execute("DROP FUNCTION IF EXISTS backtest_runs_guard()")
    op.drop_index("ix_backtest_runs_created", "backtest_runs")
    op.drop_table("backtest_runs")
