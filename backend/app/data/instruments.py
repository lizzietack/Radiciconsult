"""Instrument catalogue (also seeded into the `instruments` table by migration 0002)."""

from dataclasses import dataclass


@dataclass(frozen=True)
class Instrument:
    symbol: str
    asset_class: str  # metal | fx | crypto | index
    display_name: str
    pip_size: str
    provider_symbols: dict[str, str]


INSTRUMENTS: dict[str, Instrument] = {
    i.symbol: i
    for i in [
        Instrument(
            "XAUUSD", "metal", "Gold / US Dollar", "0.01", {"oanda": "XAU_USD", "twelvedata": "XAU/USD"}
        ),
        Instrument(
            "XAGUSD", "metal", "Silver / US Dollar", "0.001", {"oanda": "XAG_USD", "twelvedata": "XAG/USD"}
        ),
        Instrument(
            "EURUSD", "fx", "Euro / US Dollar", "0.0001", {"oanda": "EUR_USD", "twelvedata": "EUR/USD"}
        ),
        Instrument(
            "GBPUSD",
            "fx",
            "British Pound / US Dollar",
            "0.0001",
            {"oanda": "GBP_USD", "twelvedata": "GBP/USD"},
        ),
        Instrument(
            "USDJPY", "fx", "US Dollar / Japanese Yen", "0.01", {"oanda": "USD_JPY", "twelvedata": "USD/JPY"}
        ),
        Instrument(
            "AUDUSD",
            "fx",
            "Australian Dollar / US Dollar",
            "0.0001",
            {"oanda": "AUD_USD", "twelvedata": "AUD/USD"},
        ),
        Instrument(
            "USDCHF", "fx", "US Dollar / Swiss Franc", "0.0001", {"oanda": "USD_CHF", "twelvedata": "USD/CHF"}
        ),
        Instrument(
            "USDCAD",
            "fx",
            "US Dollar / Canadian Dollar",
            "0.0001",
            {"oanda": "USD_CAD", "twelvedata": "USD/CAD"},
        ),
        # Crypto is catalogued but has no provider until the crypto adapter is added.
        Instrument("BTCUSD", "crypto", "Bitcoin / US Dollar", "0.01", {}),
    ]
}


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
