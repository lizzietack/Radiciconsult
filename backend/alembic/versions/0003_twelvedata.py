"""Twelve Data as a market data provider: quote type and provider symbols

Revision ID: 0003
Revises: 0002
Create Date: 2026-12-03
"""

import json

import sqlalchemy as sa
from alembic import op

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None

TWELVEDATA = {
    "XAUUSD": "XAU/USD",
    "XAGUSD": "XAG/USD",
    "EURUSD": "EUR/USD",
    "GBPUSD": "GBP/USD",
    "USDJPY": "USD/JPY",
    "AUDUSD": "AUD/USD",
    "USDCHF": "USD/CHF",
    "USDCAD": "USD/CAD",
}


def upgrade() -> None:
    # "bid_ask": two-sided price; "last": single last price stored as bid == ask (no spread known).
    op.add_column("quotes", sa.Column("quote_type", sa.String(8), nullable=False, server_default="bid_ask"))
    for sym, psym in TWELVEDATA.items():
        op.execute(
            sa.text(
                "UPDATE instruments SET provider_symbols = provider_symbols || CAST(:p AS jsonb) "
                "WHERE symbol = :s"
            ).bindparams(p=json.dumps({"twelvedata": psym}), s=sym)
        )


def downgrade() -> None:
    op.execute("UPDATE instruments SET provider_symbols = provider_symbols - 'twelvedata'")
    op.drop_column("quotes", "quote_type")
