"""Markets: which are switched on, their prices and latest decision, and the MT5 bridge check."""

import asyncio
from datetime import UTC, datetime
from typing import Annotated, Any

from fastapi import APIRouter, Body, Depends, HTTPException
from sqlalchemy import desc, select
from sqlalchemy.orm import Session

from app.data import instruments, markets, queries, status, sync
from app.data.providers.base import ProviderError
from app.db.session import get_db
from app.models import AnalysisRunRow, ConsensusReportRow
from app.workers.celery_app import celery_app

router = APIRouter(prefix="/markets", tags=["markets"])
DbDep = Annotated[Session, Depends(get_db)]
SOURCE = {
    "mt5": "MetaTrader 5 (your demo account, through the bridge)",
    "binance": "Binance public market data (USDT prices)",
    "twelvedata": "Twelve Data",
    "oanda": "OANDA",
}


def _symbol(symbol: str) -> str:
    try:
        return instruments.get(symbol).symbol
    except ValueError as e:
        raise HTTPException(404, str(e)) from e


def _row(db: Session, sym: str, on: bool, quotes: dict) -> dict:
    inst = instruments.get(sym)
    provider = queries.primary_provider(sym)
    h1 = queries.candles(db, sym, "H1", limit=3, provider=provider) if on else None
    c = db.scalars(
        select(ConsensusReportRow)
        .where(ConsensusReportRow.instrument == sym)
        .order_by(desc(ConsensusReportRow.created_at))
        .limit(1)
    ).first()
    running = db.scalars(
        select(AnalysisRunRow.id)
        .where(AnalysisRunRow.instrument == sym, AnalysisRunRow.status == "running")
        .limit(1)
    ).first()
    q = quotes.get(sym)
    return {
        "symbol": sym,
        "display_name": inst.display_name,
        "asset_class": inst.asset_class,
        "provider": provider,
        "source": SOURCE.get(provider, provider),
        "enabled": on,
        "always_on": sym == markets.ALWAYS,
        "unit": inst.contract.unit if inst.contract else None,
        "quote": q if q and q.get("provider") == provider else None,
        "change": queries.daily_change(db, sym) if on else None,
        "h1": {"freshness": h1["freshness"], "bars": len(h1["candles"])} if h1 else None,
        "latest_decision": {
            "decision": c.decision,
            "at": c.created_at.isoformat(),
            "approved": c.approved,
            "run_id": str(c.run_id),
        }
        if c
        else None,
        "running": running is not None,
    }


@router.get("")
def overview(db: DbDep) -> dict:
    on = set(markets.enabled(db))
    quotes = {q["instrument"]: q for q in queries.latest_quotes(db)}
    rows = [_row(db, s, s in on, quotes) for s in (markets.ALWAYS, *instruments.SELECTABLE)]
    used = list(dict.fromkeys(["mt5", "binance"]))
    st = status.all_status(extra=used)
    return {
        "markets": rows,
        "providers": {p: st.get(p) for p in used},
        "now": datetime.now(UTC).isoformat(),
    }


@router.put("/{symbol}")
def switch(symbol: str, db: DbDep, body: Annotated[dict[str, Any], Body()]) -> dict:
    sym = _symbol(symbol)
    if set(body) != {"enabled"} or not isinstance(body["enabled"], bool):
        raise HTTPException(422, 'send {"enabled": true} or {"enabled": false}')
    try:
        on = markets.set_enabled(db, sym, body["enabled"])
    except ValueError as e:
        raise HTTPException(422, str(e)) from e
    task = celery_app.send_task("hq.market.sync_symbol", args=[sym]).id if body["enabled"] else None
    return {"symbol": sym, "enabled": sym in on, "sync_task_id": task}


@router.post("/{symbol}/refresh", status_code=202)
def refresh(symbol: str, db: DbDep) -> dict:
    sym = _symbol(symbol)
    if sym not in markets.enabled(db):
        raise HTTPException(409, f"{sym} is switched off")
    return {"symbol": sym, "task_id": celery_app.send_task("hq.market.sync_symbol", args=[sym]).id}


@router.post("/{symbol}/analyse", status_code=202)
def analyse(symbol: str, db: DbDep) -> dict:
    """Starts one analyst-team run for a switched-on market (markets other than gold run only on request).
    Only one run happens at a time across all markets, because the local models are shared."""
    sym = _symbol(symbol)
    if sym not in markets.enabled(db):
        raise HTTPException(409, f"{sym} is switched off")
    busy = db.scalars(
        select(AnalysisRunRow.instrument).where(AnalysisRunRow.status == "running").limit(1)
    ).first()
    if busy:
        raise HTTPException(409, f"a {busy} run is in progress; try again when it finishes")
    return {"symbol": sym, "task_id": celery_app.send_task("hq.agents.analyse", args=[sym]).id}


@router.post("/mt5/check")
def check_mt5() -> dict:
    """Asks the bridge on your PC whether MT5 is reachable, which account it is on, and its clock."""
    try:
        client = sync.client_for("mt5")
    except ProviderError as e:
        return {"reachable": False, "error": e.message}

    async def go() -> dict:
        try:
            h = await client.health()
            names = {}
            for s in instruments.SELECTABLE:
                if instruments.get(s).asset_class == "fx":
                    try:
                        names[s] = await client.broker_symbol(s)
                    except ProviderError as e:
                        names[s] = None if "no symbol" in e.message else names.get(s)
            return {"reachable": True, "health": h, "symbols": names}
        except ProviderError as e:
            return {"reachable": False, "error": e.message}
        finally:
            await client.aclose()

    return asyncio.run(go())
