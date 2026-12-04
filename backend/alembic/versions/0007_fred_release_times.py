"""Move stored FRED release events from midnight UTC to the standard 08:30 New York release time.

FRED gives release dates only. They were stored at 00:00 UTC, so the event blackout ran around midnight
instead of around the real 08:30 ET release. time_known stays false.

Revision ID: 0007
Revises: 0006
Create Date: 2026-12-04
"""

from alembic import op

revision = "0007"
down_revision = "0006"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        UPDATE economic_events
        SET scheduled_at = (((scheduled_at AT TIME ZONE 'UTC')::date + time '08:30')
                            AT TIME ZONE 'America/New_York'),
            updated_at = now()
        WHERE provider = 'fred' AND NOT time_known
          AND (scheduled_at AT TIME ZONE 'UTC')::time = time '00:00'
        """
    )


def downgrade() -> None:
    op.execute(
        """
        UPDATE economic_events
        SET scheduled_at = ((scheduled_at AT TIME ZONE 'UTC')::date::timestamp AT TIME ZONE 'UTC')
        WHERE provider = 'fred' AND NOT time_known
        """
    )
