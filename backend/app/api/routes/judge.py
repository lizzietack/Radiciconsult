"""Claude's final judgement of market direction."""

from typing import Annotated

import redis
from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from app.agents import judge
from app.core.config import get_settings
from app.data import instruments
from app.db.session import get_db
from app.workers.celery_app import celery_app

router = APIRouter(tags=["judge"])
DbDep = Annotated[Session, Depends(get_db)]


def _symbol(symbol: str) -> str:
    try:
        return instruments.get(symbol).symbol
    except ValueError as e:
        raise HTTPException(404, str(e)) from e


def _config() -> dict:
    s = get_settings()
    try:
        used = judge.calls_today()
    except redis.RedisError:  # Redis down: report unknown rather than fail the read
        used = None
    return {
        "configured": bool(s.anthropic_api_key.get_secret_value()),
        "enabled": s.claude_judge_enabled,
        "model": s.claude_judge_model,
        "effort": s.claude_judge_effort,
        "interval_minutes": s.claude_judge_interval_minutes,
        "calls_today": used,
        "max_calls_per_day": s.claude_judge_max_calls_per_day,
    }


@router.get("/judge/{symbol}/latest")
def latest_verdict(symbol: str, db: DbDep) -> dict:
    rows = judge.latest(db, _symbol(symbol), 1)
    return {"judge": _config(), "verdict": rows[0] if rows else None}


@router.get("/judge/{symbol}")
def verdict_history(symbol: str, db: DbDep, limit: Annotated[int, Query(ge=1, le=200)] = 20) -> list[dict]:
    return judge.latest(db, _symbol(symbol), limit)


@router.post("/judge/{symbol}")
def request_verdict(symbol: str) -> dict:
    """Queue a judgement now (counts toward the daily cap). Poll /sync/result/{task_id}."""
    sym = _symbol(symbol)
    t = celery_app.send_task("hq.agents.judge", kwargs={"symbol": sym})
    return {"task_id": t.id, "instrument": sym}
