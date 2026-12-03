from datetime import UTC, datetime, timedelta
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.data import instruments, queries, snapshot, status
from app.data.timeframes import TIMEFRAMES
from app.db.session import get_db
from app.models import MarketSnapshotRow
from app.workers.celery_app import celery_app

router = APIRouter(tags=["market"])
DbDep = Annotated[Session, Depends(get_db)]
Timeframe = Literal["M5", "M15", "M30", "H1", "H4", "D1", "W1"]


def _symbol(symbol: str) -> str:
    try:
        return instruments.get(symbol).symbol
    except ValueError as e:
        raise HTTPException(404, str(e)) from e


@router.get("/market/instruments")
def list_instruments() -> list[dict]:
    return [
        {
            "symbol": i.symbol,
            "asset_class": i.asset_class,
            "display_name": i.display_name,
            "providers": sorted(i.provider_symbols),
        }
        for i in instruments.INSTRUMENTS.values()
    ]


@router.get("/market/timeframes")
def list_timeframes() -> list[str]:
    return list(TIMEFRAMES)


@router.get("/market/candles/{symbol}")
def get_candles(
    symbol: str, db: DbDep, timeframe: Timeframe = "H1", limit: Annotated[int, Query(ge=1, le=5000)] = 500
) -> dict:
    return queries.candles(db, _symbol(symbol), timeframe, limit)


@router.get("/market/quotes")
def get_quotes(db: DbDep) -> list[dict]:
    return queries.latest_quotes(db)


@router.get("/market/summary/{symbol}")
def get_summary(symbol: str, db: DbDep) -> dict:
    sym = _symbol(symbol)
    quote = next((q for q in queries.latest_quotes(db) if q["instrument"] == sym), None)
    return {"instrument": sym, "quote": quote, "daily": queries.daily_change(db, sym)}


@router.get("/market/macro")
def get_macro(db: DbDep) -> list[dict]:
    return queries.macro_latest(db)


@router.get("/news")
def get_news(
    db: DbDep,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    topic: str | None = None,
    min_relevance: Annotated[int, Query(ge=0, le=20)] = 0,
) -> list[dict]:
    return queries.news(db, limit, topic, min_relevance)


@router.get("/calendar")
def get_calendar(
    db: DbDep,
    days_back: Annotated[int, Query(ge=0, le=30)] = 1,
    days_ahead: Annotated[int, Query(ge=0, le=60)] = 14,
    min_importance: Literal["low", "medium", "high"] = "low",
    country: Annotated[list[str] | None, Query()] = None,
) -> list[dict]:
    now = datetime.now(UTC)
    return queries.events(
        db, now - timedelta(days=days_back), now + timedelta(days=days_ahead), min_importance, country
    )


@router.get("/providers")
def get_providers() -> dict:
    return status.all_status()


SYNC_JOBS = {
    "quotes": ("hq.market.sync_quotes", []),
    "candles": ("hq.market.sync_candles", [list(TIMEFRAMES)]),
    "macro": ("hq.market.sync_macro", []),
    "news": ("hq.news.sync_news", []),
    "calendar": ("hq.news.sync_calendar", []),
}


@router.post("/sync/{job}")
def trigger_sync(job: Literal["quotes", "candles", "macro", "news", "calendar"]) -> dict:
    name, args = SYNC_JOBS[job]
    res = celery_app.send_task(name, args=args)
    return {"job": job, "task_id": res.id}


@router.get("/sync/result/{task_id}")
def sync_result(task_id: str) -> dict:
    r = celery_app.AsyncResult(task_id)
    return {"task_id": task_id, "state": r.state, "result": r.result if r.successful() else None}


@router.post("/market/snapshots/{symbol}")
def create_snapshot(symbol: str, db: DbDep) -> dict:
    row = snapshot.build(db, _symbol(symbol))
    return _snap(row)


@router.get("/market/snapshots/{symbol}/latest")
def latest_snapshot(symbol: str, db: DbDep) -> dict:
    row = db.scalars(
        select(MarketSnapshotRow)
        .where(MarketSnapshotRow.instrument == _symbol(symbol))
        .order_by(MarketSnapshotRow.created_at.desc())
        .limit(1)
    ).first()
    if row is None:
        raise HTTPException(404, "no snapshot yet")
    return _snap(row)


def _snap(row: MarketSnapshotRow) -> dict:
    return {
        "id": str(row.id),
        "instrument": row.instrument,
        "created_at": row.created_at.isoformat(),
        "validation_status": row.validation_status,
        "data_quality": row.data_quality,
        "payload": row.payload,
    }
