"""market intelligence: instruments, candles, quotes, macro, news, economic events, snapshots

Revision ID: 0002
Revises: 0001
Create Date: 2026-12-03
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None

PRICE = sa.Numeric(20, 8)
TS = sa.DateTime(timezone=True)

INSTRUMENTS = [
    ("XAUUSD", "metal", "Gold / US Dollar", "0.01", {"oanda": "XAU_USD"}),
    ("XAGUSD", "metal", "Silver / US Dollar", "0.001", {"oanda": "XAG_USD"}),
    ("EURUSD", "fx", "Euro / US Dollar", "0.0001", {"oanda": "EUR_USD"}),
    ("GBPUSD", "fx", "British Pound / US Dollar", "0.0001", {"oanda": "GBP_USD"}),
    ("USDJPY", "fx", "US Dollar / Japanese Yen", "0.01", {"oanda": "USD_JPY"}),
    ("AUDUSD", "fx", "Australian Dollar / US Dollar", "0.0001", {"oanda": "AUD_USD"}),
    ("USDCHF", "fx", "US Dollar / Swiss Franc", "0.0001", {"oanda": "USD_CHF"}),
    ("USDCAD", "fx", "US Dollar / Canadian Dollar", "0.0001", {"oanda": "USD_CAD"}),
    ("BTCUSD", "crypto", "Bitcoin / US Dollar", "0.01", {}),
]


def _hypertable(table: str, interval: str) -> None:
    op.execute(
        "DO $$ BEGIN IF EXISTS (SELECT 1 FROM pg_extension WHERE extname='timescaledb') THEN "
        f"PERFORM create_hypertable('{table}', 'ts', chunk_time_interval => INTERVAL '{interval}', "
        "if_not_exists => TRUE); END IF; END $$;"
    )


def upgrade() -> None:
    inst = op.create_table(
        "instruments",
        sa.Column("symbol", sa.String(16), primary_key=True),
        sa.Column("asset_class", sa.String(16), nullable=False),
        sa.Column("display_name", sa.String(64), nullable=False),
        sa.Column("pip_size", sa.Numeric(12, 8), nullable=False),
        sa.Column("provider_symbols", postgresql.JSONB, nullable=False, server_default="{}"),
    )
    op.bulk_insert(
        inst,
        [
            {"symbol": s, "asset_class": a, "display_name": d, "pip_size": p, "provider_symbols": ps}
            for s, a, d, p, ps in INSTRUMENTS
        ],
    )

    op.create_table(
        "candles",
        sa.Column("instrument", sa.String(16), sa.ForeignKey("instruments.symbol"), primary_key=True),
        sa.Column("timeframe", sa.String(4), primary_key=True),
        sa.Column("provider", sa.String(32), primary_key=True),
        sa.Column("ts", TS, primary_key=True),
        sa.Column("open", PRICE, nullable=False),
        sa.Column("high", PRICE, nullable=False),
        sa.Column("low", PRICE, nullable=False),
        sa.Column("close", PRICE, nullable=False),
        sa.Column("volume", sa.Integer),
        sa.Column("volume_type", sa.String(16), nullable=False, server_default="tick"),
        sa.Column("bid_close", PRICE),
        sa.Column("ask_close", PRICE),
        sa.Column("complete", sa.Boolean, nullable=False),
        sa.Column("retrieved_at", TS, nullable=False),
        sa.Column("validation_status", sa.String(16), nullable=False),
        sa.Column("validation_issues", postgresql.JSONB, nullable=False, server_default="[]"),
        sa.CheckConstraint("timeframe IN ('M5','M15','M30','H1','H4','D1','W1')", name="ck_candles_tf"),
    )
    _hypertable("candles", "7 days")

    op.create_table(
        "quotes",
        sa.Column("instrument", sa.String(16), sa.ForeignKey("instruments.symbol"), primary_key=True),
        sa.Column("provider", sa.String(32), primary_key=True),
        sa.Column("ts", TS, primary_key=True),
        sa.Column("bid", PRICE, nullable=False),
        sa.Column("ask", PRICE, nullable=False),
        sa.Column("tradeable", sa.Boolean, nullable=False),
        sa.Column("retrieved_at", TS, nullable=False),
        sa.Column("validation_status", sa.String(16), nullable=False),
    )
    _hypertable("quotes", "1 day")

    op.create_table(
        "macro_observations",
        sa.Column("series_id", sa.String(32), primary_key=True),
        sa.Column("obs_date", sa.Date, primary_key=True),
        sa.Column("provider", sa.String(32), primary_key=True),
        sa.Column("value", sa.Numeric(20, 6)),
        sa.Column("realtime_start", sa.Date),
        sa.Column("retrieved_at", TS, nullable=False),
    )

    op.create_table(
        "news_items",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("provider", sa.String(32), nullable=False),
        sa.Column("provider_id", sa.String(64)),
        sa.Column("source", sa.String(100), nullable=False),
        sa.Column("url", sa.Text, nullable=False),
        sa.Column("title", sa.Text, nullable=False),
        sa.Column("summary", sa.Text, nullable=False, server_default=""),
        sa.Column("category", sa.String(64)),
        sa.Column("published_at", TS, nullable=False),
        sa.Column("retrieved_at", TS, nullable=False),
        sa.Column("topics", postgresql.ARRAY(sa.String), nullable=False, server_default="{}"),
        sa.Column("relevance", sa.Integer, nullable=False, server_default="0"),
        sa.Column("content_hash", sa.String(64), nullable=False, unique=True),
        sa.Column("validation_status", sa.String(16), nullable=False),
        sa.Column("validation_issues", postgresql.JSONB, nullable=False, server_default="[]"),
    )
    op.create_index("ix_news_items_published_at", "news_items", ["published_at"])
    op.create_index(
        "uq_news_provider_id",
        "news_items",
        ["provider", "provider_id"],
        unique=True,
        postgresql_where=sa.text("provider_id IS NOT NULL"),
    )

    op.create_table(
        "economic_events",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("provider", sa.String(32), nullable=False),
        sa.Column("country", sa.String(8), nullable=False),
        sa.Column("event", sa.Text, nullable=False),
        sa.Column("scheduled_at", TS, nullable=False),
        sa.Column("time_known", sa.Boolean, nullable=False),
        sa.Column("importance", sa.String(16), nullable=False),
        sa.Column("actual", sa.Numeric(20, 6)),
        sa.Column("forecast", sa.Numeric(20, 6)),
        sa.Column("previous", sa.Numeric(20, 6)),
        sa.Column("unit", sa.String(32)),
        sa.Column("source_url", sa.Text),
        sa.Column("retrieved_at", TS, nullable=False),
        sa.Column("updated_at", TS, nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("provider", "country", "event", "scheduled_at", name="uq_econ_event"),
    )
    op.create_index("ix_economic_events_scheduled_at", "economic_events", ["scheduled_at"])

    op.create_table(
        "market_snapshots",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("instrument", sa.String(16), sa.ForeignKey("instruments.symbol"), nullable=False),
        sa.Column("created_at", TS, nullable=False, server_default=sa.func.now()),
        sa.Column("payload", postgresql.JSONB, nullable=False),
        sa.Column("data_quality", postgresql.JSONB, nullable=False),
        sa.Column("validation_status", sa.String(16), nullable=False),
    )
    op.create_index("ix_market_snapshots_instrument", "market_snapshots", ["instrument", "created_at"])
    op.execute(
        "CREATE TRIGGER market_snapshots_append_only BEFORE UPDATE OR DELETE ON market_snapshots "
        "FOR EACH ROW EXECUTE FUNCTION forbid_mutation();"
    )


def downgrade() -> None:
    for t in ("market_snapshots", "economic_events", "news_items", "macro_observations", "quotes", "candles"):
        op.drop_table(t)
    op.drop_table("instruments")
