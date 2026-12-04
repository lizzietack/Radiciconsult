"""Alerts (append-only). Read state lives in app_settings, not on the rows.

Revision ID: 0010
Revises: 0009
Create Date: 2026-12-04
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0010"
down_revision = "0009"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "alerts",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("occurred_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("rule", sa.String(32), nullable=False),
        sa.Column("severity", sa.String(8), nullable=False),
        sa.Column("instrument", sa.String(16), nullable=True),
        sa.Column("title", sa.Text, nullable=False),
        sa.Column("body", sa.Text, nullable=False, server_default=""),
        sa.Column("link", sa.String(128), nullable=True),
        sa.Column("dedupe_key", sa.String(160), nullable=False),
        sa.Column("payload", postgresql.JSONB, nullable=False, server_default="{}"),
        sa.CheckConstraint("severity in ('info','warning','critical')", name="ck_alert_severity"),
        sa.UniqueConstraint("dedupe_key", name="uq_alert_dedupe"),
    )
    op.create_index("ix_alerts_created", "alerts", ["created_at"])
    op.create_index("ix_alerts_rule_created", "alerts", ["rule", "created_at"])
    op.execute(
        "CREATE TRIGGER alerts_append_only BEFORE UPDATE OR DELETE ON alerts "
        "FOR EACH ROW EXECUTE FUNCTION forbid_mutation();"
    )


def downgrade() -> None:
    op.execute("DROP TRIGGER IF EXISTS alerts_append_only ON alerts")
    op.drop_index("ix_alerts_rule_created", "alerts")
    op.drop_index("ix_alerts_created", "alerts")
    op.drop_table("alerts")
