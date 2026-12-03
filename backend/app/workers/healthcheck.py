"""Container health checks for worker roles.

python -m app.workers.healthcheck worker <queue>   # the queue's worker answers a broadcast ping
python -m app.workers.healthcheck beat             # scheduler: heartbeats are being dispatched
"""

import json
import socket
import sys
from datetime import UTC, datetime

import redis

from app.core.config import get_settings


def check_worker(queue: str) -> bool:
    from app.workers.celery_app import celery_app

    name = f"{queue}@{socket.gethostname()}"
    reply = celery_app.control.ping(destination=[name], timeout=3.0)
    return any(name in r for r in reply)


def check_beat(max_age_s: int = 150) -> bool:
    r = redis.Redis.from_url(get_settings().redis_url, socket_timeout=3)
    now = datetime.now(UTC)
    for key in r.scan_iter("hq:heartbeat:*"):
        raw = r.get(key)
        if raw and (now - datetime.fromisoformat(json.loads(raw)["at"])).total_seconds() < max_age_s:
            return True
    return False


if __name__ == "__main__":
    role = sys.argv[1]
    ok = check_worker(sys.argv[2]) if role == "worker" else check_beat()
    sys.exit(0 if ok else 1)
