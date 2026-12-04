"""Paper trading: account, orders and positions, kept apart from the AI recommendations (consensus_reports).

An order may change only while pending, and a position only while open; once final, a row is frozen, and
nothing is ever deleted. One open position per account and instrument.

Revision ID: 0008
Revises: 0007
Create Date: 2026-12-04
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0008"
down_revision = "0007"
branch_labels = None
depends_on = None

UUID = postgresql.UUID(as_uuid=True)
JSONB = postgresql.JSONB
NUM = sa.Numeric(14, 4)


def _now(name: str = "created_at"):
    return sa.Column(name, sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False)


def upgrade() -> None:
    op.create_table(
        "paper_accounts",
        sa.Column("id", UUID, primary_key=True),
        sa.Column("name", sa.String(64), nullable=False, unique=True),
        sa.Column("starting_balance", NUM, nullable=False),
        sa.Column("currency", sa.String(3), nullable=False, server_default="USD"),
        sa.Column("assumptions", JSONB, nullable=False, server_default="{}"),
        _now(),
        sa.CheckConstraint("starting_balance > 0", name="ck_paper_account_balance"),
    )

    op.create_table(
        "paper_orders",
        sa.Column("id", UUID, primary_key=True),
        sa.Column("account_id", UUID, sa.ForeignKey("paper_accounts.id"), nullable=False, index=True),
        sa.Column("consensus_id", UUID, sa.ForeignKey("consensus_reports.id"), nullable=True),
        sa.Column("position_id", UUID, nullable=True),
        sa.Column("instrument", sa.String(16), nullable=False),
        sa.Column("purpose", sa.String(8), nullable=False),
        sa.Column("side", sa.String(4), nullable=False),
        sa.Column("status", sa.String(10), nullable=False),
        sa.Column("reason", sa.Text, nullable=True),
        sa.Column("requested_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("plan", JSONB, nullable=False, server_default="{}"),
        sa.Column("qty", NUM, nullable=True),
        sa.Column("filled_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("fill_price", NUM, nullable=True),
        sa.Column("fill_mid", NUM, nullable=True),
        sa.Column("spread_cost", NUM, nullable=True),
        sa.Column("slippage", NUM, nullable=True),
        sa.Column("price_source", sa.String(16), nullable=True),
        _now(),
        _now("updated_at"),
        sa.CheckConstraint("purpose in ('open','close')", name="ck_paper_order_purpose"),
        sa.CheckConstraint("side in ('buy','sell')", name="ck_paper_order_side"),
        sa.CheckConstraint(
            "status in ('pending','filled','cancelled','rejected')", name="ck_paper_order_status"
        ),
        sa.CheckConstraint(
            "status <> 'filled' or (filled_at is not null and fill_price is not null and qty > 0)",
            name="ck_paper_order_filled",
        ),
        sa.CheckConstraint(
            "status not in ('cancelled','rejected') or reason is not null", name="ck_paper_order_why"
        ),
    )
    # One order per AI recommendation: a decision is acted on (or refused) once.
    op.create_index(
        "uq_paper_order_consensus",
        "paper_orders",
        ["consensus_id"],
        unique=True,
        postgresql_where=sa.text("purpose = 'open' and consensus_id is not null"),
    )

    op.create_table(
        "paper_positions",
        sa.Column("id", UUID, primary_key=True),
        sa.Column("account_id", UUID, sa.ForeignKey("paper_accounts.id"), nullable=False, index=True),
        sa.Column("entry_order_id", UUID, sa.ForeignKey("paper_orders.id"), nullable=False, unique=True),
        sa.Column("consensus_id", UUID, sa.ForeignKey("consensus_reports.id"), nullable=True),
        sa.Column("instrument", sa.String(16), nullable=False),
        sa.Column("side", sa.String(5), nullable=False),
        sa.Column("qty", NUM, nullable=False),
        sa.Column("entry_price", NUM, nullable=False),
        sa.Column("entry_mid", NUM, nullable=False),
        sa.Column("stop", NUM, nullable=False),
        sa.Column("target", NUM, nullable=True),
        sa.Column("planned_rr", sa.Float, nullable=True),
        sa.Column("rr_at_fill", sa.Float, nullable=True),
        sa.Column("risk_usd", NUM, nullable=False),
        sa.Column("opened_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("max_hold_until", sa.DateTime(timezone=True), nullable=False),
        sa.Column("status", sa.String(6), nullable=False),
        sa.Column("closed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("exit_price", NUM, nullable=True),
        sa.Column("exit_mid", NUM, nullable=True),
        sa.Column("exit_reason", sa.String(16), nullable=True),
        sa.Column("gross_pnl", NUM, nullable=True),
        sa.Column("execution_cost", NUM, nullable=True),
        sa.Column("commission", NUM, nullable=True),
        sa.Column("swap", NUM, nullable=True),
        sa.Column("net_pnl", NUM, nullable=True),
        sa.Column("r_multiple", sa.Float, nullable=True),
        sa.Column("assumptions", JSONB, nullable=False, server_default="{}"),
        _now(),
        _now("updated_at"),
        sa.CheckConstraint("side in ('long','short')", name="ck_paper_pos_side"),
        sa.CheckConstraint("status in ('open','closed')", name="ck_paper_pos_status"),
        sa.CheckConstraint("qty > 0", name="ck_paper_pos_qty"),
        sa.CheckConstraint(
            "status <> 'closed' or (closed_at is not null and exit_price is not null and net_pnl is not null "
            "and exit_reason is not null)",
            name="ck_paper_pos_closed",
        ),
    )
    op.create_index(
        "uq_paper_one_open_position",
        "paper_positions",
        ["account_id", "instrument"],
        unique=True,
        postgresql_where=sa.text("status = 'open'"),
    )

    # Frozen once final; never deleted.
    op.execute(
        """
        CREATE OR REPLACE FUNCTION paper_freeze() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
          IF TG_OP = 'DELETE' THEN
            RAISE EXCEPTION 'table % keeps every row (DELETE rejected)', TG_TABLE_NAME;
          END IF;
          IF (TG_TABLE_NAME = 'paper_orders' AND OLD.status <> 'pending')
             OR (TG_TABLE_NAME = 'paper_positions' AND OLD.status <> 'open') THEN
            RAISE EXCEPTION 'row % of % is final and cannot change', OLD.id, TG_TABLE_NAME;
          END IF;
          RETURN NEW;
        END $$;
        """
    )
    for t in ("paper_orders", "paper_positions"):
        op.execute(
            f"CREATE TRIGGER {t}_freeze BEFORE UPDATE OR DELETE ON {t} FOR EACH ROW EXECUTE FUNCTION paper_freeze();"
        )
    op.execute(
        "CREATE TRIGGER paper_accounts_append_only BEFORE UPDATE OR DELETE ON paper_accounts "
        "FOR EACH ROW EXECUTE FUNCTION forbid_mutation();"
    )


def downgrade() -> None:
    op.execute("DROP TRIGGER IF EXISTS paper_accounts_append_only ON paper_accounts")
    for t in ("paper_orders", "paper_positions"):
        op.execute(f"DROP TRIGGER IF EXISTS {t}_freeze ON {t}")
    op.execute("DROP FUNCTION IF EXISTS paper_freeze()")
    op.drop_index("uq_paper_one_open_position", "paper_positions")
    op.drop_table("paper_positions")
    op.drop_index("uq_paper_order_consensus", "paper_orders")
    op.drop_table("paper_orders")
    op.drop_table("paper_accounts")
