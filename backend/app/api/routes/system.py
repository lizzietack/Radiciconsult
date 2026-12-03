import asyncio
import json
from dataclasses import asdict
from datetime import UTC, datetime
from typing import Annotated

import redis
from fastapi import APIRouter, Depends, Query
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.db.session import get_db
from app.llm.ollama import OllamaClient
from app.models import SystemEvent
from app.workers.celery_app import QUEUES, celery_app

router = APIRouter(prefix="/system", tags=["system"])
SettingsDep = Annotated[Settings, Depends(get_settings)]
DbDep = Annotated[Session, Depends(get_db)]


@router.get("/info")
def info(settings: SettingsDep) -> dict:
    return {
        "trading_mode": settings.trading_mode,
        "broker_execution": "not available in this release",
        "cloud_llm_enabled": settings.cloud_llm_enabled,
        "display_timezone": settings.display_timezone,
        "server_time_utc": datetime.now(UTC).isoformat(),
        "phase": 2,
    }


@router.get("/ollama")
async def ollama_status(settings: SettingsDep) -> dict:
    client = OllamaClient(settings.ollama_base_url, settings.ollama_timeout_seconds)
    try:
        st = await client.status(settings.ollama_default_model)
    finally:
        await client.aclose()
    return {**asdict(st), "default_model": settings.ollama_default_model}


@router.get("/workers")
async def workers() -> dict:
    """Ping Celery workers; reports which queues currently have a live consumer."""

    def _inspect() -> dict:
        # A single broadcast: any worker that answers active_queues is alive.
        return celery_app.control.inspect(timeout=1.5).active_queues() or {}

    try:
        res = await asyncio.to_thread(_inspect)
    except Exception as e:  # noqa: BLE001
        return {"error": type(e).__name__, "queues": {q: [] for q in QUEUES}}
    by_queue: dict[str, list[str]] = {q: [] for q in QUEUES}
    for worker, qs in res.items():
        for q in qs:
            by_queue.setdefault(q["name"], []).append(worker)
    return {"workers": sorted(res.keys()), "queues": by_queue, "heartbeats": _heartbeats(), "busy": _busy()}


def _busy() -> dict:
    """What a worker is busy with (a long job stops it answering heartbeats)."""
    try:
        raw = redis.Redis.from_url(get_settings().redis_url, socket_timeout=2).get("hq:busy:agents")
    except redis.RedisError:
        return {}
    return {"agents": json.loads(raw)} if raw else {}


def _heartbeats() -> dict:
    r = redis.Redis.from_url(get_settings().redis_url, socket_timeout=2)
    out = {}
    for q in QUEUES:
        raw = r.get(f"hq:heartbeat:{q}")
        out[q] = json.loads(raw) if raw else None
    return out


@router.get("/events")
def events(db: DbDep, limit: Annotated[int, Query(ge=1, le=500)] = 50) -> list[dict]:
    rows = db.scalars(select(SystemEvent).order_by(SystemEvent.occurred_at.desc()).limit(limit)).all()
    return [
        {
            "id": str(r.id),
            "occurred_at": r.occurred_at.isoformat(),
            "level": r.level,
            "source": r.source,
            "event_type": r.event_type,
            "message": r.message,
            "payload": r.payload,
        }
        for r in rows
    ]
