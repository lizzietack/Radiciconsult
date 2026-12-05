"""Persistence for validated provider data. All writes are idempotent upserts."""

from datetime import datetime

from sqlalchemy import func, literal_column, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.data import news_rules
from app.data.types import Candle, EconomicEventRecord, MacroObservation, NewsRecord, Quote, ValidationStatus
from app.data.validation import validate_candle, validate_news, validate_quote, validate_series
from app.models import CandleRow, EconomicEventRow, MacroObservationRow, NewsItemRow, QuoteRow


def volume_type(provider: str) -> str:
    """OANDA and MT5 report tick volume; Binance exchange volume; Twelve Data none for OTC forex/metals."""
    return {"oanda": "tick", "mt5": "tick", "binance": "exchange"}.get(provider, "none")


def store_candles(db: Session, candles: list[Candle], now: datetime) -> dict:
    """Validates and upserts. Rejected bars are stored with status=rejected (auditable) but never
    served as analysis input. A stored complete bar is never overwritten; incomplete bars are updated."""
    if not candles:
        return {
            "stored": 0,
            "rejected": 0,
            "series": {"status": "rejected", "issues": [{"code": "empty_series"}]},
        }
    series = validate_series(candles, now)
    seen = set()
    rows = []
    rejected = 0
    for c in candles:
        if c.ts in seen:
            continue  # duplicate within the batch: keep the first, series report records it
        seen.add(c.ts)
        rep = validate_candle(c, now)
        rejected += rep.status == ValidationStatus.REJECTED
        rows.append(
            {
                "instrument": c.instrument,
                "timeframe": c.timeframe,
                "provider": c.provider,
                "ts": c.ts,
                "open": c.open,
                "high": c.high,
                "low": c.low,
                "close": c.close,
                "volume": c.volume,
                "volume_type": volume_type(c.provider),
                "bid_close": c.bid_close,
                "ask_close": c.ask_close,
                "complete": c.complete,
                "retrieved_at": c.retrieved_at,
                "validation_status": rep.status.value,
                "validation_issues": rep.issues,
            }
        )
    stmt = insert(CandleRow).values(rows)
    ex = stmt.excluded
    stmt = stmt.on_conflict_do_update(
        index_elements=["instrument", "timeframe", "provider", "ts"],
        set_={
            k: getattr(ex, k)
            for k in (
                "open",
                "high",
                "low",
                "close",
                "volume",
                "bid_close",
                "ask_close",
                "complete",
                "retrieved_at",
                "validation_status",
                "validation_issues",
            )
        },
        where=CandleRow.complete.is_(False),
    )
    db.execute(stmt)
    db.commit()
    return {"stored": len(rows), "rejected": rejected, "series": series.as_dict()}


def store_quotes(db: Session, quotes: list[Quote], now: datetime) -> dict:
    rows, rejected = [], 0
    for q in quotes:
        rep = validate_quote(q, now, max_age=None)
        rejected += rep.status == ValidationStatus.REJECTED
        rows.append(
            {
                "instrument": q.instrument,
                "provider": q.provider,
                "ts": q.ts,
                "bid": q.bid,
                "ask": q.ask,
                "tradeable": q.tradeable,
                "quote_type": q.quote_type,
                "retrieved_at": q.retrieved_at,
                "validation_status": rep.status.value,
            }
        )
    if rows:
        db.execute(insert(QuoteRow).values(rows).on_conflict_do_nothing())
        db.commit()
    return {"stored": len(rows), "rejected": rejected}


def store_macro(db: Session, obs: list[MacroObservation]) -> dict:
    if not obs:
        return {"stored": 0}
    rows = [
        {
            "series_id": o.series_id,
            "obs_date": o.obs_date,
            "provider": o.provider,
            "value": o.value,
            "realtime_start": o.realtime_start,
            "retrieved_at": o.retrieved_at,
        }
        for o in obs
    ]
    stmt = insert(MacroObservationRow).values(rows)
    # FRED revises data; the latest vintage wins (realtime_start records which vintage).
    stmt = stmt.on_conflict_do_update(
        index_elements=["series_id", "obs_date", "provider"],
        set_={
            "value": stmt.excluded.value,
            "realtime_start": stmt.excluded.realtime_start,
            "retrieved_at": stmt.excluded.retrieved_at,
        },
    )
    db.execute(stmt)
    db.commit()
    return {"stored": len(rows)}


def store_news(db: Session, items: list[NewsRecord], now: datetime) -> dict:
    inserted = dup = rejected = 0
    batch_hashes: set[str] = set()
    for n in items:
        h = news_rules.content_hash(n.title)
        if h in batch_hashes:
            dup += 1
            continue
        batch_hashes.add(h)
        rep = validate_news(n, now)
        rejected += rep.status == ValidationStatus.REJECTED
        tags, score = news_rules.topics(n.title, n.summary)
        stmt = (
            insert(NewsItemRow)
            .values(
                provider=n.provider,
                provider_id=n.provider_id,
                source=n.source,
                url=n.url,
                title=n.title,
                summary=n.summary,
                category=n.category,
                published_at=n.published_at,
                retrieved_at=n.retrieved_at,
                topics=tags,
                relevance=score,
                content_hash=h,
                validation_status=rep.status.value,
                validation_issues=rep.issues,
            )
            .on_conflict_do_nothing()
            .returning(literal_column("1"))
        )
        # Run on the Core connection with a literal RETURNING: through the ORM path the statement reports
        # the client-side default id even when ON CONFLICT DO NOTHING inserted nothing, and rowcount is -1.
        if db.connection().execute(stmt).first() is not None:
            inserted += 1
        else:
            dup += 1
    db.commit()
    return {"inserted": inserted, "duplicates": dup, "rejected": rejected}


def store_events(db: Session, events: list[EconomicEventRecord]) -> dict:
    if not events:
        return {"stored": 0}
    uniq = {(e.provider, e.country, e.event, e.scheduled_at): e for e in events}
    rows = [
        {
            "provider": e.provider,
            "country": e.country,
            "event": e.event,
            "scheduled_at": e.scheduled_at,
            "time_known": e.time_known,
            "importance": e.importance,
            "actual": e.actual,
            "forecast": e.forecast,
            "previous": e.previous,
            "unit": e.unit,
            "source_url": e.source_url,
            "retrieved_at": e.retrieved_at,
        }
        for e in uniq.values()
    ]
    stmt = insert(EconomicEventRow).values(rows)
    ex = stmt.excluded
    stmt = stmt.on_conflict_do_update(
        constraint="uq_econ_event",
        set_={
            "actual": ex.actual,
            "forecast": ex.forecast,
            "previous": ex.previous,
            "importance": ex.importance,
            "retrieved_at": ex.retrieved_at,
            "updated_at": func.now(),
        },
    )
    db.execute(stmt)
    db.commit()
    return {"stored": len(rows)}


def latest_candle_ts(db: Session, instrument: str, timeframe: str, provider: str) -> datetime | None:
    return db.scalar(
        select(func.max(CandleRow.ts)).where(
            CandleRow.instrument == instrument,
            CandleRow.timeframe == timeframe,
            CandleRow.provider == provider,
            CandleRow.complete.is_(True),
        )
    )
