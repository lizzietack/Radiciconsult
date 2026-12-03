"""foundation: timescaledb extension, system_events, app_settings, immutability helper

Revision ID: 0001
Revises:
Create Date: 2026-12-03
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    # TimescaleDB is optional: enable it when the server image provides it.
    op.execute(
        "DO $$ BEGIN "
        "IF EXISTS (SELECT 1 FROM pg_available_extensions WHERE name = 'timescaledb') THEN "
        "CREATE EXTENSION IF NOT EXISTS timescaledb; END IF; END $$;"
    )
    # Shared trigger function for append-only audit tables (attached per table in later phases).
    op.execute(
        """
        CREATE OR REPLACE FUNCTION forbid_mutation() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
          RAISE EXCEPTION 'table % is append-only (% rejected)', TG_TABLE_NAME, TG_OP;
        END $$;
        """
    )
    op.create_table(
        "system_events",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("occurred_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("level", sa.String(16), nullable=False),
        sa.Column("source", sa.String(64), nullable=False),
        sa.Column("event_type", sa.String(64), nullable=False),
        sa.Column("message", sa.Text, nullable=False),
        sa.Column("payload", postgresql.JSONB, nullable=False, server_default="{}"),
    )
    op.create_index("ix_system_events_occurred_at", "system_events", ["occurred_at"])
    op.create_index("ix_system_events_event_type", "system_events", ["event_type"])
    op.execute(
        "CREATE TRIGGER system_events_append_only BEFORE UPDATE OR DELETE ON system_events "
        "FOR EACH ROW EXECUTE FUNCTION forbid_mutation();"
    )
    op.create_table(
        "app_settings",
        sa.Column("key", sa.String(128), primary_key=True),
        sa.Column("value", postgresql.JSONB, nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )


def downgrade() -> None:
    op.drop_table("app_settings")
    op.drop_table("system_events")
    op.execute("DROP FUNCTION IF EXISTS forbid_mutation()")
