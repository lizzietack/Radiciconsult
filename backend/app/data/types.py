"""Provider-independent records. Every record carries provenance and validation fields."""

from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal
from enum import StrEnum


class ValidationStatus(StrEnum):
    VALID = "valid"
    WARNING = "warning"  # usable, with flagged issues (e.g. suspicious spike, unexpected gap)
    REJECTED = "rejected"  # must not be used for analysis


@dataclass(frozen=True)
class Candle:
    instrument: str  # internal symbol, e.g. XAUUSD
    timeframe: str  # M5..W1
    ts: datetime  # bar open time, UTC
    open: Decimal
    high: Decimal
    low: Decimal
    close: Decimal
    volume: int | None  # OANDA: tick volume; Twelve Data FX/metals: none (OTC, no central volume)
    complete: bool
    provider: str
    retrieved_at: datetime
    bid_close: Decimal | None = None
    ask_close: Decimal | None = None


@dataclass(frozen=True)
class Quote:
    instrument: str
    ts: datetime
    bid: Decimal
    ask: Decimal
    tradeable: bool
    provider: str
    retrieved_at: datetime
    # "bid_ask": real two-sided price (OANDA). "last": a single last price (Twelve Data) stored as
    # bid == ask; it has no spread, and consumers must show spread as unavailable, not zero.
    quote_type: str = "bid_ask"

    @property
    def mid(self) -> Decimal:
        return (self.bid + self.ask) / 2

    @property
    def spread(self) -> Decimal | None:
        return None if self.quote_type == "last" else self.ask - self.bid


@dataclass(frozen=True)
class MacroObservation:
    series_id: str
    obs_date: date
    value: Decimal | None  # FRED "." (no value) -> None
    provider: str
    retrieved_at: datetime
    realtime_start: date | None = None


@dataclass(frozen=True)
class NewsRecord:
    provider: str
    provider_id: str | None
    source: str
    url: str
    title: str
    summary: str
    category: str | None
    published_at: datetime
    retrieved_at: datetime
    related: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class EconomicEventRecord:
    provider: str
    country: str
    event: str
    scheduled_at: datetime  # UTC; when time_known is False only the date is meaningful
    time_known: bool
    importance: str  # low | medium | high | unknown
    actual: Decimal | None
    forecast: Decimal | None
    previous: Decimal | None
    unit: str | None
    retrieved_at: datetime
    source_url: str | None = None
