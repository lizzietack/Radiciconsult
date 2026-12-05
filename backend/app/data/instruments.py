"""Instrument catalogue (also kept in the `instruments` table: migrations 0002 and 0014).

Each instrument has a price source per provider and, for paper trading, a contract: the unit traded, the
smallest size, and the cost assumptions used when the price source gives no real bid/ask. Gold's costs are
the dashboard-editable PAPER_* settings; the others are fixed assumptions stated on the page.
"""

from dataclasses import dataclass


@dataclass(frozen=True)
class Contract:
    unit: str  # what qty counts: oz | units (of the base currency) | coins
    qty_step: float  # sizes are rounded down to this
    min_qty: float
    spread: float  # full bid/ask spread in price units, used only when the source has no real bid/ask
    slippage: float  # price units, against you on every market and stop fill
    tp_trade_through: float  # a take-profit needs price this far beyond it
    swap_long: float  # cost per unit per night held (in the quote currency)
    swap_short: float
    rollover: str  # ny (17:00 New York, Wednesday counts 3) | utc (00:00 UTC every day)


@dataclass(frozen=True)
class Instrument:
    symbol: str
    asset_class: str  # metal | fx | crypto | index
    display_name: str
    pip_size: str
    provider_symbols: dict[str, str]
    contract: Contract | None = None

    @property
    def price_decimals(self) -> int:
        """Decimals to show a price with: forex one more than the pip (5, or 3 for yen), else the pip's."""
        d = len(self.pip_size.split(".")[1]) if "." in self.pip_size else 0
        return d + 1 if self.asset_class == "fx" else d

    def fmt(self, x: float | None) -> str:
        return "n/a" if x is None else f"{x:.{self.price_decimals}f}"

    @property
    def base(self) -> str:
        return self.symbol[:3]

    @property
    def quote(self) -> str:
        return self.symbol[3:]


def _fx(pip: float) -> Contract:
    # Assumptions: 1.0 pip spread, 0.2 pip slippage, 0.2 pip trade-through; financing 0.5 pip per unit-night
    # either way (real swaps differ by broker, pair and direction, and change with interest rates).
    return Contract("units", 1000, 1000, pip, 0.2 * pip, 0.2 * pip, 0.05 * pip, 0.05 * pip, "ny")


def _crypto(spread: float, step: float) -> Contract:
    # Assumptions: the given spread, slippage a quarter of it, no trade-through. No financing: the prices are
    # spot prices, and spot holdings pay none (a CFD broker would charge some; that is not modelled).
    return Contract("coins", step, step, spread, spread / 4, 0.0, 0.0, 0.0, "utc")


GOLD = Contract("oz", 0.01, 0.01, 0.35, 0.10, 0.10, 0.40, 0.10, "ny")

INSTRUMENTS: dict[str, Instrument] = {
    i.symbol: i
    for i in [
        Instrument(
            "XAUUSD",
            "metal",
            "Gold / US Dollar",
            "0.01",
            {"oanda": "XAU_USD", "twelvedata": "XAU/USD"},
            GOLD,
        ),
        Instrument(
            "XAGUSD", "metal", "Silver / US Dollar", "0.001", {"oanda": "XAG_USD", "twelvedata": "XAG/USD"}
        ),
        Instrument(
            "EURUSD",
            "fx",
            "Euro / US Dollar",
            "0.0001",
            {"oanda": "EUR_USD", "twelvedata": "EUR/USD", "mt5": "EURUSD"},
            _fx(0.0001),
        ),
        Instrument(
            "GBPUSD",
            "fx",
            "British Pound / US Dollar",
            "0.0001",
            {"oanda": "GBP_USD", "twelvedata": "GBP/USD", "mt5": "GBPUSD"},
            _fx(0.0001),
        ),
        Instrument(
            "USDJPY",
            "fx",
            "US Dollar / Japanese Yen",
            "0.01",
            {"oanda": "USD_JPY", "twelvedata": "USD/JPY", "mt5": "USDJPY"},
            _fx(0.01),
        ),
        Instrument(
            "AUDUSD",
            "fx",
            "Australian Dollar / US Dollar",
            "0.0001",
            {"oanda": "AUD_USD", "twelvedata": "AUD/USD", "mt5": "AUDUSD"},
            _fx(0.0001),
        ),
        Instrument(
            "NZDUSD",
            "fx",
            "New Zealand Dollar / US Dollar",
            "0.0001",
            {"oanda": "NZD_USD", "twelvedata": "NZD/USD", "mt5": "NZDUSD"},
            _fx(0.0001),
        ),
        Instrument(
            "USDCHF",
            "fx",
            "US Dollar / Swiss Franc",
            "0.0001",
            {"oanda": "USD_CHF", "twelvedata": "USD/CHF", "mt5": "USDCHF"},
            _fx(0.0001),
        ),
        Instrument(
            "USDCAD",
            "fx",
            "US Dollar / Canadian Dollar",
            "0.0001",
            {"oanda": "USD_CAD", "twelvedata": "USD/CAD", "mt5": "USDCAD"},
            _fx(0.0001),
        ),
        # Crypto prices come from Binance's public market data in USDT (a dollar stablecoin, normally within
        # a fraction of a percent of USD); they are labelled as USDT prices on the dashboard.
        Instrument(
            "BTCUSD",
            "crypto",
            "Bitcoin / US Dollar (USDT)",
            "0.01",
            {"binance": "BTCUSDT"},
            _crypto(10.0, 0.0001),
        ),
        Instrument(
            "ETHUSD",
            "crypto",
            "Ether / US Dollar (USDT)",
            "0.01",
            {"binance": "ETHUSDT"},
            _crypto(0.5, 0.001),
        ),
        Instrument(
            "SOLUSD",
            "crypto",
            "Solana / US Dollar (USDT)",
            "0.01",
            {"binance": "SOLUSDT"},
            _crypto(0.05, 0.01),
        ),
        Instrument(
            "XRPUSD",
            "crypto",
            "XRP / US Dollar (USDT)",
            "0.0001",
            {"binance": "XRPUSDT"},
            _crypto(0.0005, 1.0),
        ),
    ]
}

# Markets that can be switched on from the dashboard, besides gold (which is always on).
SELECTABLE = (
    "EURUSD",
    "GBPUSD",
    "USDJPY",
    "AUDUSD",
    "NZDUSD",
    "USDCHF",
    "USDCAD",
    "BTCUSD",
    "ETHUSD",
    "SOLUSD",
    "XRPUSD",
)
# Where each asset class gets its prices, besides gold (MARKET_DATA_PROVIDER).
CLASS_PROVIDER = {"fx": "mt5", "crypto": "binance"}


def get(symbol: str) -> Instrument:
    try:
        return INSTRUMENTS[symbol.upper()]
    except KeyError as e:
        raise ValueError(f"unknown instrument {symbol!r}") from e


def provider_symbol(symbol: str, provider: str) -> str:
    inst = get(symbol)
    if provider not in inst.provider_symbols:
        raise ValueError(f"{symbol} is not available from provider {provider!r}")
    return inst.provider_symbols[provider]


def from_provider_symbol(provider: str, psym: str) -> str | None:
    for i in INSTRUMENTS.values():
        if i.provider_symbols.get(provider) == psym:
            return i.symbol
    return None


def usd_per_quote(symbol: str, price: float) -> float:
    """Converts an amount in the instrument's quote currency to USD. Every catalogued pair has USD on one
    side, so the pair's own price is the rate: 1 for XXXUSD, 1/price for USDXXX."""
    inst = get(symbol)
    if inst.quote == "USD":
        return 1.0
    if inst.base == "USD":
        return 1.0 / price
    raise ValueError(f"{symbol} has no USD leg")


def fmt_price(symbol: str, x: float | None) -> str:
    return get(symbol).fmt(x)
