"""Alert deliveries to outside channels (Telegram). Sent or abandoned rows are final.

Revision ID: 0013
Revises: 0012
Create Date: 2026-12-05
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0013"
down_revision = "0012"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "alert_deliveries",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("alert_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("alerts.id"), nullable=False),
        sa.Column("channel", sa.String(16), nullable=False),
        sa.Column("status", sa.String(8), nullable=False),
        sa.Column("attempts", sa.Integer, nullable=False, server_default="0"),
        sa.Column("last_error", sa.Text, nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("last_attempt_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("next_attempt_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("sent_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("message_id", sa.BigInteger, nullable=True),
        sa.CheckConstraint(
            "status in ('pending','sent','failed','gave_up')", name="ck_alert_delivery_status"
        ),
        sa.CheckConstraint("status <> 'sent' or sent_at is not null", name="ck_alert_delivery_sent_at"),
        sa.UniqueConstraint("alert_id", "channel", name="uq_alert_delivery"),
    )
    op.create_index("ix_alert_deliveries_status", "alert_deliveries", ["channel", "status"])
    op.execute(
        """
        CREATE OR REPLACE FUNCTION alert_deliveries_guard() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
          IF TG_OP = 'DELETE' THEN
            RAISE EXCEPTION 'alert_deliveries rows cannot be deleted';
          END IF;
          IF OLD.status IN ('sent', 'gave_up') THEN
            RAISE EXCEPTION 'a finished alert delivery cannot be changed';
          END IF;
          IF NEW.alert_id IS DISTINCT FROM OLD.alert_id OR NEW.channel IS DISTINCT FROM OLD.channel
             OR NEW.created_at IS DISTINCT FROM OLD.created_at THEN
            RAISE EXCEPTION 'which alert and channel a delivery is for cannot be changed';
          END IF;
          RETURN NEW;
        END $$;
        """
    )
    op.execute(
        "CREATE TRIGGER alert_deliveries_guard BEFORE UPDATE OR DELETE ON alert_deliveries "
        "FOR EACH ROW EXECUTE FUNCTION alert_deliveries_guard();"
    )


def downgrade() -> None:
    op.execute("DROP TRIGGER IF EXISTS alert_deliveries_guard ON alert_deliveries")
    op.execute("DROP FUNCTION IF EXISTS alert_deliveries_guard()")
    op.drop_index("ix_alert_deliveries_status", "alert_deliveries")
    op.drop_table("alert_deliveries")
