"""Read side: data served to the API and to analysis. Rejected records are never returned as data."""

from datetime import UTC, datetime, timedelta

from sqlalchemy import desc, select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.data import instruments
from app.data.ingest import volume_type
from app.data.macro_series import MACRO_SERIES
from app.data.types import Candle
from app.data.validation import freshness, validate_series
from app.models import CandleRow, EconomicEventRow, MacroObservationRow, NewsItemRow, QuoteRow


def _to_candle(r: CandleRow) -> Candle:
    return Candle(
        r.instrument,
        r.timeframe,
        r.ts,
        r.open,
        r.high,
        r.low,
        r.close,
        r.volume,
        r.complete,
        r.provider,
        r.retrieved_at,
        r.bid_close,
        r.ask_close,
    )


def primary_provider(symbol: str | None = None) -> str:
    """The price source for a symbol: MARKET_DATA_PROVIDER for gold (and silver), MT5 for forex, Binance for
    crypto. Without a symbol: MARKET_DATA_PROVIDER (gold's)."""
    if symbol:
        inst = instruments.get(symbol)
        if inst.asset_class in instruments.CLASS_PROVIDER:
            return instruments.CLASS_PROVIDER[inst.asset_class]
    return get_settings().market_data_provider


def candles(db: Session, symbol: str, timeframe: str, limit: int = 500, provider: str | None = None) -> dict:
    instruments.get(symbol)
    provider = provider or primary_provider(symbol)
    rows = db.scalars(
        select(CandleRow)
        .where(
            CandleRow.instrument == symbol,
            CandleRow.timeframe == timeframe,
            CandleRow.provider == provider,
            CandleRow.validation_status != "rejected",
        )
        .order_by(desc(CandleRow.ts))
        .limit(limit)
    ).all()
    rows = list(reversed(rows))
    now = datetime.now(UTC)
    cs = [_to_candle(r) for r in rows]
    return {
        "instrument": symbol,
        "timeframe": timeframe,
        "provider": provider,
        "volume_type": volume_type(provider),
        "freshness": freshness(cs, now),
        "validation": validate_series(cs, now).as_dict()
        if cs
        else {"status": "rejected", "issues": [{"code": "empty_series"}]},
        "candles": [
            {
                "ts": r.ts.isoformat(),
                "open": float(r.open),
                "high": float(r.high),
                "low": float(r.low),
                "close": float(r.close),
                "volume": r.volume,
                "complete": r.complete,
                "validation_status": r.validation_status,
                "retrieved_at": r.retrieved_at.isoformat(),
            }
            for r in rows
        ],
    }


def latest_quotes(db: Session) -> list[dict]:
    out = []
    now = datetime.now(UTC)
    for sym, inst in instruments.INSTRUMENTS.items():
        r = db.scalars(
            select(QuoteRow)
            .where(QuoteRow.instrument == sym, QuoteRow.validation_status != "rejected")
            .order_by(desc(QuoteRow.ts))
            .limit(1)
        ).first()
        if r is None:
            continue
        out.append(
            {
                "instrument": sym,
                "asset_class": inst.asset_class,
                "display_name": inst.display_name,
                "bid": float(r.bid),
                "ask": float(r.ask),
                "mid": float((r.bid + r.ask) / 2),
                # A last-price quote has no spread; None, never 0.
                "spread": None if r.quote_type == "last" else float(r.ask - r.bid),
                "quote_type": r.quote_type,
                "ts": r.ts.isoformat(),
                "provider": r.provider,
                "tradeable": r.tradeable,
                "age_seconds": int((now - r.ts).total_seconds()),
                "retrieved_at": r.retrieved_at.isoformat(),
            }
        )
    return out


def daily_change(db: Session, symbol: str) -> dict | None:
    rows = db.scalars(
        select(CandleRow)
        .where(
            CandleRow.instrument == symbol,
            CandleRow.timeframe == "D1",
            CandleRow.provider == primary_provider(symbol),
            CandleRow.validation_status != "rejected",
        )
        .order_by(desc(CandleRow.ts))
        .limit(2)
    ).all()
    if len(rows) < 2:
        return None
    cur, prev = rows[0], rows[1]
    return {
        "prev_close": float(prev.close),
        "change": float(cur.close - prev.close),
        "change_pct": float((cur.close - prev.close) / prev.close * 100),
        "day_high": float(cur.high),
        "day_low": float(cur.low),
        "as_of": cur.ts.isoformat(),
    }


def macro_latest(db: Session) -> list[dict]:
    out = []
    for sid, meta in MACRO_SERIES.items():
        rows = db.scalars(
            select(MacroObservationRow)
            .where(MacroObservationRow.series_id == sid, MacroObservationRow.value.is_not(None))
            .order_by(desc(MacroObservationRow.obs_date))
            .limit(2)
        ).all()
        if not rows:
            continue
        cur = rows[0]
        prev = rows[1] if len(rows) > 1 else None
        out.append(
            {
                "series_id": sid,
                **meta,
                "value": float(cur.value),
                "date": cur.obs_date.isoformat(),
                "previous": float(prev.value) if prev else None,
                "change": float(cur.value - prev.value) if prev else None,
                "provider": cur.provider,
                "retrieved_at": cur.retrieved_at.isoformat(),
            }
        )
    return out


def news(db: Session, limit: int = 50, topic: str | None = None, min_relevance: int = 0) -> list[dict]:
    q = select(NewsItemRow).where(
        NewsItemRow.validation_status != "rejected", NewsItemRow.relevance >= min_relevance
    )
    if topic:
        q = q.where(NewsItemRow.topics.any(topic))
    rows = db.scalars(q.order_by(desc(NewsItemRow.published_at)).limit(limit)).all()
    return [
        {
            "id": str(r.id),
            "provider": r.provider,
            "source": r.source,
            "url": r.url,
            "title": r.title,
            "summary": r.summary,
            "category": r.category,
            "published_at": r.published_at.isoformat(),
            "retrieved_at": r.retrieved_at.isoformat(),
            "topics": r.topics,
            "relevance": r.relevance,
            "validation_status": r.validation_status,
        }
        for r in rows
    ]


def events(
    db: Session,
    start: datetime,
    end: datetime,
    min_importance: str = "low",
    countries: list[str] | None = None,
) -> list[dict]:
    levels = {"low": ["low", "medium", "high", "unknown"], "medium": ["medium", "high"], "high": ["high"]}
    q = select(EconomicEventRow).where(
        EconomicEventRow.scheduled_at >= start,
        EconomicEventRow.scheduled_at < end,
        EconomicEventRow.importance.in_(levels[min_importance]),
    )
    if countries:
        q = q.where(EconomicEventRow.country.in_([c.upper() for c in countries]))
    rows = db.scalars(q.order_by(EconomicEventRow.scheduled_at)).all()
    return [
        {
            "id": str(r.id),
            "provider": r.provider,
            "country": r.country,
            "event": r.event,
            "scheduled_at": r.scheduled_at.isoformat(),
            "time_known": r.time_known,
            "importance": r.importance,
            "actual": _f(r.actual),
            "forecast": _f(r.forecast),
            "previous": _f(r.previous),
            "unit": r.unit,
            "source_url": r.source_url,
            "retrieved_at": r.retrieved_at.isoformat(),
        }
        for r in rows
    ]


def _f(v):
    return float(v) if v is not None else None


def upcoming_high_impact(db: Session, hours: int = 48) -> list[dict]:
    now = datetime.now(UTC)
    return events(db, now - timedelta(hours=1), now + timedelta(hours=hours), "high")
