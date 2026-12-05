"""MetaTrader 5 prices through the bridge on the host PC (bridge/mt5_bridge.py). READ-ONLY.

The bridge serves M5, M15, M30 and H1 bars with times already converted to UTC, and the latest bid/ask.
H4, D1 and W1 are built here from H1 bars on UTC boundaries (00/04/08… UTC, midnight UTC, Monday), the same
alignment the other providers use; a broker's own daily bar starts at its server midnight instead. Volumes
are tick volumes.
"""

from datetime import UTC, datetime, timedelta
from decimal import Decimal

import httpx

from app.data import instruments
from app.data.providers.base import (
    ProviderBadResponse,
    ProviderNotConfigured,
    guarded_get,
    json_body,
    utcnow,
)
from app.data.timeframes import duration
from app.data.types import Candle, Quote

NAME = "mt5"
NATIVE = ("M5", "M15", "M30", "H1")
BUILT = ("H4", "D1", "W1")
MAX_COUNT = 50_000


def period_start(ts: datetime, timeframe: str) -> datetime:
    if timeframe == "H4":
        return ts.replace(hour=ts.hour - ts.hour % 4, minute=0, second=0, microsecond=0)
    day = ts.replace(hour=0, minute=0, second=0, microsecond=0)
    if timeframe == "D1":
        return day
    if timeframe == "W1":
        return day - timedelta(days=day.weekday())
    raise ValueError(timeframe)


def aggregate(h1: list[Candle], timeframe: str, instrument: str, now: datetime) -> list[Candle]:
    """Builds H4/D1/W1 from H1 bars. The oldest group is dropped (it may have started before the first H1
    bar fetched). A bar is complete once its period has ended."""
    groups: dict[datetime, list[Candle]] = {}
    for b in sorted(h1, key=lambda b: b.ts):
        groups.setdefault(period_start(b.ts, timeframe), []).append(b)
    keys = sorted(groups)[1:]
    out = []
    for k in keys:
        g = groups[k]
        vols = [b.volume for b in g if b.volume is not None]
        out.append(
            Candle(
                instrument=instrument,
                timeframe=timeframe,
                ts=k,
                open=g[0].open,
                high=max(b.high for b in g),
                low=min(b.low for b in g),
                close=g[-1].close,
                volume=sum(vols) if vols else None,
                complete=k + duration(timeframe) <= now,
                provider=NAME,
                retrieved_at=g[-1].retrieved_at,
            )
        )
    return out


class Mt5Client:
    def __init__(
        self,
        base_url: str,
        token: str,
        symbols: dict[str, str] | None = None,
        timeout: float = 15.0,
        transport: httpx.AsyncBaseTransport | None = None,
    ):
        if not token:
            raise ProviderNotConfigured(
                NAME, "MT5_BRIDGE_TOKEN is not set: start the bridge with scripts\\mt5-bridge.ps1"
            )
        self._override = symbols or {}
        self._names: list[str] | None = None
        self._client = httpx.AsyncClient(
            base_url=base_url.rstrip("/"),
            timeout=timeout,
            transport=transport,
            headers={"X-Bridge-Token": token},
        )

    async def aclose(self) -> None:
        await self._client.aclose()

    async def health(self) -> dict:
        return json_body(await guarded_get(self._client, NAME, "/health"), NAME)

    async def broker_symbol(self, instrument: str) -> str:
        """The broker's name for an instrument: the override, an exact match, or the shortest name that
        starts with it (brokers add suffixes such as EURUSD.pro or EURUSDm)."""
        if instrument in self._override:
            return self._override[instrument]
        if self._names is None:
            self._names = json_body(await guarded_get(self._client, NAME, "/symbols"), NAME).get(
                "symbols", []
            )
        code = instruments.provider_symbol(instrument, NAME)
        if code in self._names:
            return code
        cands = sorted((n for n in self._names if n.upper().startswith(code)), key=len)
        if not cands:
            raise ProviderBadResponse(
                NAME,
                f"the broker has no symbol for {instrument}; set MT5_SYMBOLS in .env if it uses another name",
            )
        return cands[0]

    async def _bars(self, instrument: str, timeframe: str, count: int) -> list[Candle]:
        sym = await self.broker_symbol(instrument)
        body = json_body(
            await guarded_get(
                self._client,
                NAME,
                "/rates",
                params={"symbol": sym, "timeframe": timeframe, "count": max(1, min(count, MAX_COUNT))},
            ),
            NAME,
        )
        if body.get("symbol") != sym or body.get("timeframe") != timeframe:
            raise ProviderBadResponse(
                NAME, f"asked {sym} {timeframe}, got {body.get('symbol')} {body.get('timeframe')}"
            )
        now, step = utcnow(), duration(timeframe)
        out = []
        for b in body.get("bars", []):
            ts = datetime.fromtimestamp(int(b["t"]), UTC)
            out.append(
                Candle(
                    instrument=instrument,
                    timeframe=timeframe,
                    ts=ts,
                    open=Decimal(str(b["o"])),
                    high=Decimal(str(b["h"])),
                    low=Decimal(str(b["l"])),
                    close=Decimal(str(b["c"])),
                    volume=int(b["v"]) if b.get("v") is not None else None,
                    complete=ts + step <= now,
                    provider=NAME,
                    retrieved_at=now,
                )
            )
        return out

    async def candles(
        self, instrument: str, timeframe: str, *, count: int = 500, start: datetime | None = None
    ) -> list[Candle]:
        now = utcnow()
        if timeframe in NATIVE:
            step = duration(timeframe)
            n = count if start is None else int((now - start) / step) + 2
            return await self._bars(instrument, timeframe, n)
        if timeframe not in BUILT:
            raise ValueError(f"unsupported timeframe {timeframe}")
        span = duration(timeframe)
        hours = (
            count * span / timedelta(hours=1) if start is None else (now - start + span) / timedelta(hours=1)
        )
        h1 = await self._bars(instrument, "H1", int(hours + span / timedelta(hours=1)) + 2)
        bars = aggregate(h1, timeframe, instrument, now)
        if start is not None:
            bars = [b for b in bars if b.ts >= start]
        return bars

    async def quotes(self, symbols: list[str]) -> list[Quote]:
        out = []
        for s in symbols:
            sym = await self.broker_symbol(s)
            t = json_body(await guarded_get(self._client, NAME, "/tick", params={"symbol": sym}), NAME)
            if t.get("t") is None:
                continue  # the bridge does not know the server clock yet: no time, so no quote
            out.append(
                Quote(
                    instrument=s,
                    ts=datetime.fromtimestamp(int(t["t"]), UTC),
                    bid=Decimal(str(t["bid"])),
                    ask=Decimal(str(t["ask"])),
                    tradeable=True,
                    provider=NAME,
                    retrieved_at=utcnow(),
                )
            )
        return out
