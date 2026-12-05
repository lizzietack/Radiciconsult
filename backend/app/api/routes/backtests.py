"""Backtests on stored data. Starting one runs only database work on the paper worker (no model, broker or
data-provider call); loading more history makes one data-provider request per timeframe and is limited to
once every few hours."""

import uuid
from typing import Annotated

from fastapi import APIRouter, Body, Depends, HTTPException
from sqlalchemy.orm import Session

from app.backtest import service
from app.db.session import get_db
from app.models import BacktestRunRow
from app.workers.celery_app import celery_app

router = APIRouter(prefix="/backtests", tags=["backtests"])
DbDep = Annotated[Session, Depends(get_db)]


@router.get("")
def overview(db: DbDep) -> dict:
    return {"runs": service.runs(db), "coverage": service.coverage(db), "options": service.options()}


@router.get("/{run_id}")
def get_run(run_id: uuid.UUID, db: DbDep) -> dict:
    row = db.get(BacktestRunRow, run_id)
    if row is None:
        raise HTTPException(404, "no such backtest")
    return service.serialize(row, full=True)


@router.post("", status_code=202)
def start(db: DbDep, body: Annotated[dict, Body()]) -> dict:
    kind = body.get("kind")
    try:
        row = service.create(db, kind, {k: v for k, v in body.items() if k != "kind"})
    except service.Busy as e:
        raise HTTPException(409, str(e)) from e
    except ValueError as e:
        raise HTTPException(422, str(e)) from e
    celery_app.send_task("hq.backtest.run", args=[str(row.id)])
    return service.serialize(row)


@router.post("/history", status_code=202)
def load_history(db: DbDep) -> dict:
    ok, why = service.history_allowed(db)
    if not ok:
        raise HTTPException(429, why)
    service.mark_requested(db)
    t = celery_app.send_task("hq.market.load_history")
    return {"queued": True, "task_id": t.id}
