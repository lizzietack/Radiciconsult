"""Alerts raised by the alert rules (append-only: an alert is written once and never changed).

Whether an alert has been read is not stored on the row: the dashboard keeps one "read through"
time in app_settings, so the alert history itself stays an untouched audit record.
"""

import uuid
from datetime import datetime

from sqlalchemy import DateTime, String, Text, func
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class AlertRow(Base):
    __tablename__ = "alerts"
    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    occurred_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))  # when the thing happened
    rule: Mapped[str] = mapped_column(String(32))
    severity: Mapped[str] = mapped_column(String(8))  # info | warning | critical
    instrument: Mapped[str | None] = mapped_column(String(16), nullable=True)
    title: Mapped[str] = mapped_column(Text)
    body: Mapped[str] = mapped_column(Text, default="")
    link: Mapped[str | None] = mapped_column(String(128), nullable=True)  # dashboard page to open
    dedupe_key: Mapped[str] = mapped_column(String(160), unique=True)  # one alert per event
    payload: Mapped[dict] = mapped_column(JSONB, default=dict)
