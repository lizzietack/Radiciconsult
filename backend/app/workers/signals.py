"""Record worker start/stop as system events (low volume, auditable)."""

import logging
import socket

from celery.signals import task_prerun, worker_ready, worker_shutdown
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.logging import configure_logging
from app.db.session import get_engine
from app.models import SystemEvent

configure_logging(get_settings().log_level)
log = logging.getLogger(__name__)


def _record(event_type: str) -> None:
    try:
        with Session(get_engine()) as s:
            s.add(
                SystemEvent(
                    level="INFO",
                    source="worker",
                    event_type=event_type,
                    message=f"worker {event_type}",
                    payload={"host": socket.gethostname()},
                )
            )
            s.commit()
    except Exception:
        log.warning("could not record worker lifecycle event", exc_info=True)


@worker_ready.connect
def _ready(sender=None, **_):
    _record("worker_started")


@worker_shutdown.connect
def _shutdown(sender=None, **_):
    _record("worker_stopped")


@task_prerun.connect
def _apply_dashboard_settings(**_):
    """Settings changed on the dashboard reach every task without a restart."""
    from app.core import runtime

    runtime.sync()
