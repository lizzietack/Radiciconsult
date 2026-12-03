"""Celery application shared by all worker roles.

Each Compose worker service consumes a single queue so workloads stay isolated:
  agents  -> agent-orchestrator (concurrency 1: one local LLM job at a time)
  market  -> market-data-worker
  news    -> news-worker
  paper   -> paper-trading-worker
"""

from celery import Celery

from app.core.config import get_settings

QUEUES = ("agents", "market", "news", "paper")

settings = get_settings()
celery_app = Celery(
    "hq",
    broker=settings.redis_url,
    backend=settings.redis_url,
    include=["app.workers.tasks", "app.workers.data_tasks", "app.workers.signals"],
)


def _data_schedule() -> dict:
    from app.data.sync import CANDLE_SCHEDULE

    sched: dict = {
        "quotes": {"task": "hq.market.sync_quotes", "schedule": 15.0, "options": {"expires": 14}},
        "macro": {"task": "hq.market.sync_macro", "schedule": 6 * 3600.0},
        "news": {"task": "hq.news.sync_news", "schedule": 300.0},
        "calendar": {"task": "hq.news.sync_calendar", "schedule": 3600.0},
    }
    for tfs, every in CANDLE_SCHEDULE.items():
        sched["candles-" + "-".join(tfs)] = {
            "task": "hq.market.sync_candles",
            "schedule": every,
            "args": [list(tfs)],
            "options": {"expires": every * 0.9},
        }
    return sched


def build_schedule(data_sync_enabled: bool) -> dict:
    sched = {f"heartbeat-{q}": {"task": f"hq.{q}.heartbeat", "schedule": 60.0} for q in QUEUES}
    if data_sync_enabled:
        sched |= _data_schedule()
    return sched


celery_app.conf.update(
    task_default_queue="agents",
    task_routes={
        "hq.agents.*": {"queue": "agents"},
        "hq.market.*": {"queue": "market"},
        "hq.news.*": {"queue": "news"},
        "hq.paper.*": {"queue": "paper"},
    },
    task_acks_late=True,
    worker_prefetch_multiplier=1,
    timezone="UTC",
    enable_utc=True,
    result_expires=3600,
    broker_connection_retry_on_startup=True,
    beat_schedule=build_schedule(settings.data_sync_enabled),
)
