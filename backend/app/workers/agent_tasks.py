"""Agent tasks (agents queue, concurrency 1)."""

from datetime import UTC, datetime, timedelta

from app.agents import judge
from app.core.config import get_settings
from app.data import instruments
from app.data.market_hours import is_open
from app.db.session import session_scope
from app.workers.celery_app import celery_app


@celery_app.task(name="hq.agents.judge", soft_time_limit=600, time_limit=660)
def run_judge(symbol: str = "XAUUSD", scheduled: bool = False) -> dict:
    if scheduled:
        # Spend nothing while the market is closed: nothing new to judge.
        ac = instruments.get(symbol).asset_class
        now = datetime.now(UTC)
        if not (is_open(ac, now) or is_open(ac, now - timedelta(minutes=30))):
            return {"status": "skipped", "detail": "market_closed"}
        s = get_settings()
        if not s.claude_judge_enabled or not s.anthropic_api_key.get_secret_value():
            return {"status": "not_configured"}
    with session_scope() as db:
        return judge.judge(db, symbol).as_dict()
