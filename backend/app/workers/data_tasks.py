"""Market-data and news tasks. Each wraps an async sync job from app.data.sync."""

import asyncio

from app.data import sync
from app.workers.celery_app import celery_app


@celery_app.task(name="hq.market.sync_candles", soft_time_limit=240, time_limit=300)
def sync_candles(
    timeframes: list[str], symbols: list[str] | None = None, skip_when_closed: bool = False
) -> dict:
    return asyncio.run(sync.sync_candles(timeframes, symbols, skip_when_closed=skip_when_closed))


@celery_app.task(name="hq.market.sync_quotes", soft_time_limit=30, time_limit=45)
def sync_quotes(skip_when_closed: bool = False) -> dict:
    return asyncio.run(sync.sync_quotes(skip_when_closed=skip_when_closed))


@celery_app.task(name="hq.market.sync_macro", soft_time_limit=240, time_limit=300)
def sync_macro() -> dict:
    return asyncio.run(sync.sync_macro())


@celery_app.task(name="hq.news.sync_news", soft_time_limit=60, time_limit=90)
def sync_news() -> dict:
    return asyncio.run(sync.sync_news())


@celery_app.task(name="hq.news.sync_calendar", soft_time_limit=120, time_limit=150)
def sync_calendar() -> dict:
    return asyncio.run(sync.sync_calendar())


@celery_app.task(name="hq.market.backfill_missing", soft_time_limit=900, time_limit=960)
def backfill_missing() -> dict:
    return asyncio.run(sync.backfill_missing())
