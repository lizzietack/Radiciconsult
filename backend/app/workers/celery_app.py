"""Celery application shared by all worker roles.

Each Compose worker service consumes a single queue so workloads stay isolated:
  agents  -> agent-orchestrator (concurrency 1: one local LLM job at a time)
  market  -> market-data-worker
  news    -> news-worker
  paper   -> paper-trading-worker
"""

from celery import Celery
from celery.signals import beat_init

from app.core.config import get_settings

QUEUES = ("agents", "market", "news", "paper")

settings = get_settings()
celery_app = Celery(
    "hq",
    broker=settings.redis_url,
    backend=settings.redis_url,
    include=[
        "app.workers.tasks",
        "app.workers.data_tasks",
        "app.workers.agent_tasks",
        "app.workers.paper_tasks",
        "app.workers.prediction_tasks",
        "app.workers.alert_tasks",
        "app.workers.backtest_tasks",
        "app.workers.signals",
    ],
)


def _data_schedule(market_provider: str = "oanda") -> dict:
    from celery.schedules import crontab

    from app.data.sync import CANDLE_SCHEDULE, TWELVEDATA_SCHEDULE

    sched: dict = {
        "macro": {"task": "hq.market.sync_macro", "schedule": 6 * 3600.0},
        "news": {"task": "hq.news.sync_news", "schedule": 300.0},
        "calendar": {"task": "hq.news.sync_calendar", "schedule": 3600.0},
    }
    if market_provider == "twelvedata":
        # Credit-metered: fixed, staggered minutes; jobs skip while the market is closed.
        for name, tfs, cron in TWELVEDATA_SCHEDULE:
            entry: dict = {"schedule": crontab(**cron), "options": {"expires": 240}}
            if tfs is None:
                entry |= {"task": "hq.market.sync_quotes", "kwargs": {"skip_when_closed": True}}
            else:
                entry |= {
                    "task": "hq.market.sync_candles",
                    "args": [list(tfs)],
                    "kwargs": {"skip_when_closed": True},
                }
            sched[name] = entry
        return sched
    sched["quotes"] = {"task": "hq.market.sync_quotes", "schedule": 15.0, "options": {"expires": 14}}
    for tfs, every in CANDLE_SCHEDULE.items():
        sched["candles-" + "-".join(tfs)] = {
            "task": "hq.market.sync_candles",
            "schedule": every,
            "args": [list(tfs)],
            "options": {"expires": every * 0.9},
        }
    return sched


def build_schedule(
    data_sync_enabled: bool,
    market_provider: str = "oanda",
    judge_interval_minutes: int = 0,
    analysis_interval_minutes: int = 0,
    paper_trading_enabled: bool = False,
    prediction_scoring_enabled: bool = False,
    alerts_enabled: bool = False,
) -> dict:
    # expires: a worker busy with a long job must not come back to a backlog of stale heartbeats.
    sched = {
        f"heartbeat-{q}": {"task": f"hq.{q}.heartbeat", "schedule": 60.0, "options": {"expires": 55}}
        for q in QUEUES
    }
    if data_sync_enabled:
        sched |= _data_schedule(market_provider)
    if data_sync_enabled:
        # Switched-on markets besides gold (MT5 forex, Binance crypto): no credit limits, so poll freely.
        sched["markets-quotes"] = {
            "task": "hq.market.sync_markets_quotes",
            "schedule": 60.0,
            "options": {"expires": 55},
        }
        sched["markets-candles"] = {
            "task": "hq.market.sync_markets_candles",
            "schedule": 300.0,
            "options": {"expires": 280},
        }
    if paper_trading_enabled:
        sched["paper-tick-markets"] = {
            "task": "hq.paper.tick_markets",
            "schedule": 60.0,
            "options": {"expires": 55},
        }
        # Stored data only (no API calls): fill simulated orders and manage the paper position.
        sched["paper-tick-XAUUSD"] = {
            "task": "hq.paper.tick",
            "schedule": 60.0,
            "kwargs": {"symbol": "XAUUSD"},
            "options": {"expires": 55},
        }
    if prediction_scoring_enabled:
        sched["predictions-score-markets"] = {
            "task": "hq.predictions.score_markets",
            "schedule": 300.0,
            "options": {"expires": 280},
        }
        # Stored data only: check judgements whose horizon has ended against the real price.
        sched["predictions-score-XAUUSD"] = {
            "task": "hq.predictions.score",
            "schedule": 300.0,
            "kwargs": {"symbol": "XAUUSD"},
            "options": {"expires": 280},
        }
    if alerts_enabled:
        sched["alerts-scan-markets"] = {
            "task": "hq.alerts.scan_markets",
            "schedule": 60.0,
            "options": {"expires": 55},
        }
        # Stored data only: run the alert rules and store new alerts for the dashboard.
        sched["alerts-scan-XAUUSD"] = {
            "task": "hq.alerts.scan",
            "schedule": 60.0,
            "kwargs": {"symbol": "XAUUSD"},
            "options": {"expires": 55},
        }
    if analysis_interval_minutes > 0:
        # The analyst team, then Claude's verdict on their reports. Replaces the standalone judge run.
        sched["analysis-XAUUSD"] = {
            "task": "hq.agents.analyse",
            "schedule": analysis_interval_minutes * 60.0,
            "kwargs": {"symbol": "XAUUSD", "scheduled": True},
            "options": {"expires": analysis_interval_minutes * 60.0 * 0.9},
        }
    elif judge_interval_minutes > 0:
        # Claude's verdict on gold. Skips (no API call) when the market is closed or no key is set.
        sched["judge-XAUUSD"] = {
            "task": "hq.agents.judge",
            "schedule": judge_interval_minutes * 60.0,
            "kwargs": {"symbol": "XAUUSD", "scheduled": True},
            "options": {"expires": judge_interval_minutes * 60.0 * 0.9},
        }
    return sched


celery_app.conf.update(
    task_default_queue="agents",
    task_routes={
        "hq.agents.*": {"queue": "agents"},
        "hq.market.*": {"queue": "market"},
        "hq.news.*": {"queue": "news"},
        "hq.paper.*": {"queue": "paper"},
        # Light, database-only jobs share the paper worker.
        "hq.predictions.*": {"queue": "paper"},
        "hq.alerts.*": {"queue": "paper"},
        "hq.backtest.*": {"queue": "paper"},
    },
    task_acks_late=True,
    # An analyst run can take over an hour on a CPU-only machine; without this, Redis would hand the
    # unacknowledged task to the worker again after the default 1 h and the run would repeat.
    broker_transport_options={"visibility_timeout": 5 * 3600},
    worker_prefetch_multiplier=1,
    timezone="UTC",
    enable_utc=True,
    result_expires=3600,
    broker_connection_retry_on_startup=True,
    beat_schedule=build_schedule(
        settings.data_sync_enabled,
        settings.market_data_provider,
        settings.claude_judge_interval_minutes,
        settings.analysis_interval_minutes if settings.analyst_team_enabled else 0,
        settings.paper_trading_enabled,
        settings.prediction_scoring_enabled,
        settings.alerts_enabled,
    ),
)


STARTUP_TASKS = (
    "hq.market.backfill_missing",
    "hq.market.sync_macro",
    "hq.news.sync_news",
    "hq.news.sync_calendar",
)


@beat_init.connect
def _startup_sync(sender=None, **_) -> None:
    """When the scheduler starts, fill empty series and refresh every provider's status once, rather than
    waiting for each job's first scheduled slot (up to 6 h for macro)."""
    if get_settings().data_sync_enabled:
        for name in STARTUP_TASKS:
            celery_app.send_task(name)
