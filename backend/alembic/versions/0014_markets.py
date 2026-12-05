"""More markets: forex majors from MT5 and crypto from Binance; paper prices and sizes to 8 decimals.

Revision ID: 0014
Revises: 0013
Create Date: 2026-12-05
"""

import json

import sqlalchemy as sa
from alembic import op

revision = "0014"
down_revision = "0013"
branch_labels = None
depends_on = None

FX = {
    "EURUSD": "EUR_USD",
    "GBPUSD": "GBP_USD",
    "USDJPY": "USD_JPY",
    "AUDUSD": "AUD_USD",
    "USDCHF": "USD_CHF",
    "USDCAD": "USD_CAD",
    "NZDUSD": "NZD_USD",
}
NEW = [
    ("NZDUSD", "fx", "New Zealand Dollar / US Dollar", "0.0001"),
    ("ETHUSD", "crypto", "Ether / US Dollar (USDT)", "0.01"),
    ("SOLUSD", "crypto", "Solana / US Dollar (USDT)", "0.01"),
    ("XRPUSD", "crypto", "XRP / US Dollar (USDT)", "0.0001"),
]
CRYPTO = {"BTCUSD": "BTCUSDT", "ETHUSD": "ETHUSDT", "SOLUSD": "SOLUSDT", "XRPUSD": "XRPUSDT"}
WIDE = {
    "paper_orders": ("qty", "fill_price", "fill_mid", "spread_cost", "slippage"),
    "paper_positions": ("qty", "entry_price", "entry_mid", "stop", "target", "exit_price", "exit_mid"),
}


COIN = {"BTCUSD": "Bitcoin", "ETHUSD": "Ether", "SOLUSD": "Solana", "XRPUSD": "XRP"}


def upgrade() -> None:
    for sym, ac, name, pip in NEW:
        op.execute(
            sa.text(
                "INSERT INTO instruments (symbol, asset_class, display_name, pip_size, provider_symbols) "
                "VALUES (:s, :a, :d, CAST(:p AS numeric), '{}'::jsonb) ON CONFLICT (symbol) DO NOTHING"
            ).bindparams(s=sym, a=ac, d=name, p=pip)
        )
    for sym, oanda in FX.items():
        ps = {"oanda": oanda, "twelvedata": oanda.replace("_", "/"), "mt5": sym}
        op.execute(
            sa.text(
                "UPDATE instruments SET provider_symbols = CAST(:ps AS jsonb) WHERE symbol = :s"
            ).bindparams(ps=json.dumps(ps), s=sym)
        )
    for sym, b in CRYPTO.items():
        op.execute(
            sa.text(
                "UPDATE instruments SET provider_symbols = CAST(:ps AS jsonb), display_name = :d WHERE symbol = :s"
            ).bindparams(
                ps=json.dumps({"binance": b}),
                d=f"{COIN[sym]} / US Dollar (USDT)",
                s=sym,
            )
        )
    for table, cols in WIDE.items():
        for c in cols:
            op.alter_column(table, c, type_=sa.Numeric(24, 8))


def downgrade() -> None:
    for table, cols in WIDE.items():
        for c in cols:
            op.alter_column(table, c, type_=sa.Numeric(14, 4))
