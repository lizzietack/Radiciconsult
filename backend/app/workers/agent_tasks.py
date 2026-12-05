"""Agent tasks (agents queue, concurrency 1)."""

import asyncio
import logging
from datetime import UTC, datetime, timedelta

from sqlalchemy import select

from app.agents import judge, team
from app.core.config import get_settings
from app.data import instruments, queries, snapshot, sync
from app.data.market_hours import is_open
from app.db.session import session_scope
from app.models import AnalysisRunRow, SystemEvent
from app.workers.celery_app import celery_app

log = logging.getLogger(__name__)


def _market_recently_open(symbol: str) -> bool:
    ac = instruments.get(symbol).asset_class
    now = datetime.now(UTC)
    return is_open(ac, now) or is_open(ac, now - timedelta(minutes=30))


def _stale_inputs(symbol: str, scope=session_scope) -> list[str]:
    """The required inputs a snapshot taken now would reject, e.g. ["candles_H1:stale", "quote"]."""
    out = []
    with scope() as db:
        for tf in snapshot.REQUIRED_TFS:
            st = queries.candles(db, symbol, tf, limit=50)["freshness"]["status"]
            if st in ("missing", "stale"):
                out.append(f"candles_{tf}:{st}")
        q = next((q for q in queries.latest_quotes(db) if q["instrument"] == symbol), None)
        old = q is not None and q["age_seconds"] > snapshot.quote_max_age(symbol).total_seconds()
        if q is None or (old and is_open(instruments.get(symbol).asset_class, datetime.now(UTC))):
            out.append("quote")  # an old quote only matters while the market is open (as in the snapshot)
    return out


def refresh_before_run(symbol: str, scope=session_scope) -> list[str]:
    """Fetch any stale required input before a run, so a run right after a restart or the PC waking from sleep
    does not start on old data. Returns what is still stale afterwards (empty when ready)."""
    stale = _stale_inputs(symbol, scope)
    if not stale:
        return []
    tfs = [x.split(":")[0].removeprefix("candles_") for x in stale if x.startswith("candles_")]
    try:
        if tfs:
            asyncio.run(sync.sync_candles(tfs, [symbol]))
        if "quote" in stale:
            asyncio.run(sync.sync_quotes([symbol]))
    except Exception:
        log.warning("refresh before run failed", exc_info=True)
    return _stale_inputs(symbol, scope)


@celery_app.task(name="hq.agents.analyse", soft_time_limit=4 * 3600, time_limit=4 * 3600 + 300)
def run_analysis(symbol: str = "XAUUSD", scheduled: bool = False) -> dict:
    """The analyst team on local models, then Claude's verdict on their reports."""
    if scheduled and not _market_recently_open(symbol):
        return {"status": "skipped", "detail": "market_closed"}
    s = get_settings()
    if not s.analyst_team_enabled:
        return {"status": "disabled"}
    with session_scope() as db:
        # Never two runs at once: a slow run must not be overlapped by the next scheduled one.
        since = datetime.now(UTC) - timedelta(minutes=s.analysis_max_minutes + 60)
        busy = db.scalars(
            select(AnalysisRunRow.id).where(
                AnalysisRunRow.status == "running", AnalysisRunRow.started_at >= since
            )
        ).first()
        if busy and team.is_busy():
            return {"status": "skipped", "detail": f"run {busy} is still in progress"}
        # A run marked running with no live progress signal was killed (worker restart): close it.
        for row in db.scalars(select(AnalysisRunRow).where(AnalysisRunRow.status == "running")).all():
            row.status, row.finished_at = "failed", datetime.now(UTC)
            row.error = "run interrupted (worker stopped or restarted)"
        db.commit()
    still_stale = refresh_before_run(symbol)
    if still_stale and scheduled:
        # Nothing would be analysed (the snapshot would be rejected), so record why and skip the run
        # rather than storing a NO TRADE made without any analysis. A manual run goes ahead and shows it.
        detail = "required data still stale after a refresh: " + ", ".join(still_stale)
        with session_scope() as db:
            db.add(
                SystemEvent(
                    level="warning",
                    source="agents",
                    event_type="analysis.skipped",
                    message=detail,
                    payload={"symbol": symbol, "stale": still_stale},
                )
            )
            db.commit()
        return {"status": "skipped", "detail": detail}
    try:
        with session_scope() as db:
            return team.run(db, symbol, trigger="scheduled" if scheduled else "manual")
    except BaseException as e:  # including the soft time limit: never leave a run marked running
        with session_scope() as db:
            for row in db.scalars(select(AnalysisRunRow).where(AnalysisRunRow.status == "running")).all():
                row.status, row.finished_at = "failed", datetime.now(UTC)
                row.error = f"run stopped: {type(e).__name__}: {str(e)[:300]}"
            db.commit()
        team.idle()
        raise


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
