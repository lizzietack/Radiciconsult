"""Where alerts are delivered. Only the dashboard exists today.

The dashboard channel is the stored alert itself: the bell and the Alerts page read the alerts table.
A future channel (Telegram, email) implements `Channel.send` and is added to CHANNELS; the scanner
calls every enabled channel for each new alert, and a failing channel never blocks the others or the
stored record. Credentials for such channels must come from secrets, never from the alert settings.
"""

import logging
from typing import Protocol

from app.models import AlertRow

log = logging.getLogger("app.alerts")


class Channel(Protocol):
    name: str
    label: str

    def enabled(self) -> bool: ...

    def send(self, alert: AlertRow) -> None: ...


class DashboardChannel:
    name = "dashboard"
    label = "Dashboard (bell and Alerts page)"

    def enabled(self) -> bool:
        return True

    def send(self, alert: AlertRow) -> None:
        """Nothing to do: the stored row is what the dashboard shows."""


CHANNELS: list[Channel] = [DashboardChannel()]
PLANNED = [
    {"name": "telegram", "label": "Telegram", "status": "not built"},
    {"name": "email", "label": "Email", "status": "not built"},
]


def deliver(alerts: list[AlertRow]) -> dict[str, int]:
    sent: dict[str, int] = {}
    for ch in CHANNELS:
        if not ch.enabled():
            continue
        for a in alerts:
            try:
                ch.send(a)
                sent[ch.name] = sent.get(ch.name, 0) + 1
            except Exception:  # one channel failing must not stop the rest
                log.exception("alert delivery failed", extra={"channel": ch.name, "alert_id": str(a.id)})
    return sent


def describe() -> list[dict]:
    return [
        {"name": c.name, "label": c.label, "status": "active" if c.enabled() else "off"} for c in CHANNELS
    ] + PLANNED
