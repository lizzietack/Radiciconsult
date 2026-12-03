"""Celery application shared by all worker roles.

Each Compose worker service consumes a single queue so workloads stay isolated:
  agents  -> agent-orchestrator (concurrency 1: one local LLM job at a time on 24 GB)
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
    include=["app.workers.tasks", "app.workers.signals"],
)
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
    beat_schedule={
        # Phase 1: heartbeat only. Real market/news polling schedules are added in Phase 2.
        f"heartbeat-{q}": {"task": f"hq.{q}.heartbeat", "schedule": 60.0}
        for q in QUEUES
    },
)
