"""Settings changed from the dashboard: an append-only history (the current values live in app_settings).

Revision ID: 0011
Revises: 0010
Create Date: 2026-12-04
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0011"
down_revision = "0010"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "settings_changes",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("changed_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("key", sa.String(64), nullable=False),
        sa.Column("old_value", postgresql.JSONB, nullable=False),
        sa.Column("new_value", postgresql.JSONB, nullable=False),
        sa.Column("action", sa.String(8), nullable=False),
        sa.Column("source", sa.String(32), nullable=False),
        sa.CheckConstraint("action in ('set','reset')", name="ck_setting_action"),
    )
    op.create_index("ix_settings_changes_changed", "settings_changes", ["changed_at"])
    op.execute(
        "CREATE TRIGGER settings_changes_append_only BEFORE UPDATE OR DELETE ON settings_changes "
        "FOR EACH ROW EXECUTE FUNCTION forbid_mutation();"
    )


def downgrade() -> None:
    op.execute("DROP TRIGGER IF EXISTS settings_changes_append_only ON settings_changes")
    op.drop_index("ix_settings_changes_changed", "settings_changes")
    op.drop_table("settings_changes")
