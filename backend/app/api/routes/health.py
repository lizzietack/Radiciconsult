"""Unauthenticated liveness/readiness probes used by Docker health checks."""

import asyncio

import redis
from fastapi import APIRouter, Response, status

from app.core.config import get_settings
from app.db.session import check_database

router = APIRouter(tags=["health"])


@router.get("/health/live")
def live() -> dict:
    return {"status": "ok"}


@router.get("/health/ready")
async def ready(response: Response) -> dict:
    checks: dict[str, dict] = {}
    try:
        checks["database"] = {"ok": True, **await asyncio.to_thread(check_database)}
    except Exception as e:  # noqa: BLE001 - report any failure as not ready
        checks["database"] = {"ok": False, "error": type(e).__name__}
    try:
        r = redis.Redis.from_url(get_settings().redis_url, socket_timeout=2)
        checks["redis"] = {"ok": bool(await asyncio.to_thread(r.ping))}
    except Exception as e:  # noqa: BLE001
        checks["redis"] = {"ok": False, "error": type(e).__name__}
    ok = all(c["ok"] for c in checks.values())
    if not ok:
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
    return {"status": "ready" if ok else "degraded", "checks": checks}
