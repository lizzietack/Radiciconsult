"""Binance public market data (no key, no account): crypto candles and best bid/ask. READ-ONLY.

Uses data-api.binance.vision, Binance's host for public market data only (it has no account or order
endpoints). Prices are in USDT. Volumes are exchange-traded volume in the coin.
"""

from datetime import UTC, datetime
from decimal import Decimal

import httpx

from app.data import instruments
from app.data.providers.base import ProviderBadResponse, guarded_get, json_body, utcnow
from app.data.timeframes import duration
from app.data.types import Candle, Quote

NAME = "binance"
BASE = "https://data-api.binance.vision"
INTERVALS = {"M5": "5m", "M15": "15m", "M30": "30m", "H1": "1h", "H4": "4h", "D1": "1d", "W1": "1w"}
MAX_LIMIT = 1000


class BinanceClient:
    def __init__(self, timeout: float = 15.0, transport: httpx.AsyncBaseTransport | None = None):
        self._client = httpx.AsyncClient(base_url=BASE, timeout=timeout, transport=transport)

    async def aclose(self) -> None:
        await self._client.aclose()

    async def candles(
        self, instrument: str, timeframe: str, *, count: int = 500, start: datetime | None = None
    ) -> list[Candle]:
        sym = instruments.provider_symbol(instrument, NAME)
        params: dict = {"symbol": sym, "interval": INTERVALS[timeframe], "limit": min(count, MAX_LIMIT)}
        if start is not None:
            params["startTime"] = int(start.timestamp() * 1000)
        rows = json_body(await guarded_get(self._client, NAME, "/api/v3/klines", params=params), NAME)
        if not isinstance(rows, list):
            raise ProviderBadResponse(NAME, "klines response is not a list")
        now, step = utcnow(), duration(timeframe)
        out = []
        for r in rows:
            ts = datetime.fromtimestamp(int(r[0]) / 1000, UTC)
            out.append(
                Candle(
                    instrument=instrument,
                    timeframe=timeframe,
                    ts=ts,
                    open=Decimal(r[1]),
                    high=Decimal(r[2]),
                    low=Decimal(r[3]),
                    close=Decimal(r[4]),
                    volume=int(Decimal(r[5])),
                    complete=ts + step <= now,
                    provider=NAME,
                    retrieved_at=now,
                )
            )
        return out

    async def quotes(self, symbols: list[str]) -> list[Quote]:
        out = []
        for s in symbols:
            sym = instruments.provider_symbol(s, NAME)
            b = json_body(
                await guarded_get(self._client, NAME, "/api/v3/ticker/bookTicker", params={"symbol": sym}),
                NAME,
            )
            if b.get("symbol") != sym:
                raise ProviderBadResponse(NAME, f"asked {sym}, got {b.get('symbol')}")
            now = utcnow()
            # The book ticker carries no time; it is the live book at the moment of the request.
            out.append(Quote(s, now, Decimal(b["bidPrice"]), Decimal(b["askPrice"]), True, NAME, now))
        return out
