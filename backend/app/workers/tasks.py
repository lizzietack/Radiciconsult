"""Phase 1 tasks: per-queue heartbeat proving each worker can reach Postgres and Redis.

Heartbeats go to Redis with a TTL (not the append-only system_events table) to avoid unbounded growth.
"""

import json
import logging
import socket
from datetime import UTC, datetime

import redis
from sqlalchemy import text

from app.core.config import get_settings
from app.db.session import get_engine
from app.workers.celery_app import QUEUES, celery_app

log = logging.getLogger(__name__)
HEARTBEAT_TTL = 180


def _make_heartbeat(queue: str):
    @celery_app.task(name=f"hq.{queue}.heartbeat")
    def heartbeat() -> dict:
        with get_engine().connect() as c:
            c.execute(text("select 1"))
        beat = {"queue": queue, "host": socket.gethostname(), "at": datetime.now(UTC).isoformat()}
        redis.Redis.from_url(get_settings().redis_url).set(
            f"hq:heartbeat:{queue}", json.dumps(beat), ex=HEARTBEAT_TTL
        )
        log.info("heartbeat", extra=beat)
        return beat

    return heartbeat


heartbeats = {q: _make_heartbeat(q) for q in QUEUES}
