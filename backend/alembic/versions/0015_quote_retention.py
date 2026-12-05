"""Quote storage: compress quotes older than 14 days and drop quotes older than 180 days.

Quotes arrive every minute per switched-on market (about 1,440 rows a day each). Paper fills and prediction
checks only ever look back days, and bars (candles) are kept in full, so old quotes are compressed and
eventually dropped. Candles are not compressed: older bars are still inserted when history is loaded.
"""

from alembic import op

revision = "0015"
down_revision = "0014"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        "ALTER TABLE quotes SET (timescaledb.compress, "
        "timescaledb.compress_segmentby = 'instrument, provider', timescaledb.compress_orderby = 'ts DESC')"
    )
    op.execute("SELECT add_compression_policy('quotes', INTERVAL '14 days', if_not_exists => true)")
    op.execute("SELECT add_retention_policy('quotes', INTERVAL '180 days', if_not_exists => true)")


def downgrade() -> None:
    op.execute("SELECT remove_retention_policy('quotes', if_exists => true)")
    op.execute("SELECT remove_compression_policy('quotes', if_exists => true)")
    op.execute(
        "DO $$ DECLARE c regclass; BEGIN "
        "FOR c IN SELECT show_chunks('quotes') LOOP PERFORM decompress_chunk(c, if_compressed => true); END LOOP; "
        "END $$"
    )
    op.execute("ALTER TABLE quotes SET (timescaledb.compress = false)")
