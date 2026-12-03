"""Agent tasks (agents queue, concurrency 1)."""

from datetime import UTC, datetime, timedelta

from app.agents import judge, team
from app.core.config import get_settings
from app.data import instruments
from app.data.market_hours import is_open
from app.db.session import session_scope
from app.workers.celery_app import celery_app


def _market_recently_open(symbol: str) -> bool:
    ac = instruments.get(symbol).asset_class
    now = datetime.now(UTC)
    return is_open(ac, now) or is_open(ac, now - timedelta(minutes=30))


@celery_app.task(name="hq.agents.analyse", soft_time_limit=4 * 3600, time_limit=4 * 3600 + 300)
def run_analysis(symbol: str = "XAUUSD", scheduled: bool = False) -> dict:
    """The analyst team on local models, then Claude's verdict on their reports."""
    if scheduled and not _market_recently_open(symbol):
        return {"status": "skipped", "detail": "market_closed"}
    if not get_settings().analyst_team_enabled:
        return {"status": "disabled"}
    with session_scope() as db:
        return team.run(db, symbol, trigger="scheduled" if scheduled else "manual")


@celery_app.task(name="hq.agents.judge", soft_time_limit=600, time_limit=660)
def run_judge(symbol: str = "XAUUSD", scheduled: bool = False) -> dict:
    if scheduled:
        # Spend nothing while the market is closed: nothing new to judge.
        if not _market_recently_open(symbol):
            return {"status": "skipped", "detail": "market_closed"}
        s = get_settings()
        if not s.claude_judge_enabled or not s.anthropic_api_key.get_secret_value():
            return {"status": "not_configured"}
    with session_scope() as db:
        return judge.judge(db, symbol).as_dict()
