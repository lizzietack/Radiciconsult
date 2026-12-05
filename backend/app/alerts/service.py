"""Scanning the rules, storing new alerts once, and the dashboard feed."""

import logging
from datetime import UTC, datetime

from sqlalchemy import desc, func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.alerts import channels, detect, rules
from app.models import AlertRow, AppSetting

log = logging.getLogger("app.alerts")
READ_KEY = "alerts.read_through"
# Rules about one market; the others (news, the calendar) are not tied to a market and run once.
# Rules run per switched-on market. Paper-trade alerts are not among them: the paper account is shared, so
# the gold scan reports every paper event once (their messages name the market).
MARKET_RULES = frozenset(
    {"price_move", "structure_change", "consensus_change", "high_disagreement", "invalidated"}
)


def scan(
    db: Session, symbol: str = "XAUUSD", now: datetime | None = None, only: frozenset[str] | None = None
) -> dict:
    """Run every enabled rule and store the alerts not raised before. Commits."""
    now = now or datetime.now(UTC)
    cfg = rules.config(db)
    created: list[AlertRow] = []
    errors: dict[str, str] = {}
    for key, fn in detect.DETECTORS.items():
        if not cfg[key]["enabled"] or (only is not None and key not in only):
            continue
        try:
            with db.begin_nested():
                cands = fn(db, symbol, now, cfg[key])
        except Exception as e:  # one broken rule must not stop the others
            log.exception("alert rule failed", extra={"rule": key})
            errors[key] = f"{type(e).__name__}: {e}"[:300]
            continue
        for c in cands:
            row_id = db.execute(
                insert(AlertRow)
                .values(
                    rule=c.rule,
                    severity=c.severity,
                    instrument=c.instrument,
                    title=c.title,
                    body=c.body,
                    link=c.link,
                    occurred_at=c.occurred_at,
                    dedupe_key=c.dedupe_key,
                    payload=c.payload,
                    created_at=now,
                )
                .on_conflict_do_nothing(index_elements=["dedupe_key"])
                .returning(AlertRow.id)
            ).scalar()
            if row_id is not None:
                created.append(db.get(AlertRow, row_id))
    db.commit()
    try:
        sent = channels.deliver(db, created, now)
    except Exception as e:  # delivery problems never undo or block the stored alerts
        db.rollback()
        log.exception("alert delivery failed")
        sent = {"dashboard": len(created)}
        errors["delivery"] = f"{type(e).__name__}: {e}"[:300]
    return {"created": len(created), "by_rule": _count(created), "delivered": sent, "errors": errors}


def _count(rows: list[AlertRow]) -> dict[str, int]:
    out: dict[str, int] = {}
    for r in rows:
        out[r.rule] = out.get(r.rule, 0) + 1
    return out


def read_through(db: Session) -> datetime | None:
    row = db.get(AppSetting, READ_KEY)
    if not row or not isinstance(row.value, dict) or not row.value.get("at"):
        return None
    return datetime.fromisoformat(row.value["at"])


def mark_read(db: Session, through: datetime | None = None) -> datetime:
    """Everything created up to `through` (default: now) counts as read. Never moves backwards."""
    t = through or datetime.now(UTC)
    cur = read_through(db)
    if cur and cur > t:
        t = cur
    row = db.get(AppSetting, READ_KEY)
    if row is None:
        db.add(AppSetting(key=READ_KEY, value={"at": t.isoformat()}))
    else:
        row.value = {"at": t.isoformat()}
    db.commit()
    return t


def serialize(r: AlertRow, seen: datetime | None, delivered: dict[str, str] | None = None) -> dict:
    return {
        "id": str(r.id),
        "created_at": r.created_at.isoformat(),
        "occurred_at": r.occurred_at.isoformat(),
        "rule": r.rule,
        "rule_label": rules.RULES[r.rule].label if r.rule in rules.RULES else r.rule,
        "severity": r.severity,
        "instrument": r.instrument,
        "title": r.title,
        "body": r.body,
        "link": r.link,
        "payload": r.payload,
        "unread": seen is None or r.created_at > seen,
        "deliveries": delivered or {},
    }


def feed(db: Session, limit: int = 50, rule: str | None = None) -> dict:
    seen = read_through(db)
    q = select(AlertRow).order_by(desc(AlertRow.created_at), desc(AlertRow.occurred_at)).limit(limit)
    if rule:
        q = q.where(AlertRow.rule == rule)
    unread_q = select(func.count()).select_from(AlertRow)
    if seen:
        unread_q = unread_q.where(AlertRow.created_at > seen)
    rows = db.scalars(q).all()
    sent = channels.statuses(db, [r.id for r in rows])
    return {
        "items": [serialize(r, seen, sent.get(str(r.id))) for r in rows],
        "unread": db.scalar(unread_q) or 0,
        "read_through": seen.isoformat() if seen else None,
    }
