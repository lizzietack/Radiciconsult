"""Alert detectors: one function per rule, reading stored data only (no API calls).

Each returns candidate alerts. A candidate's dedupe_key names the event it is about, so scanning the
same data again never raises the same alert twice; detectors can therefore look back over a window
instead of keeping a cursor.
"""

import itertools
import re
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime, timedelta

from sqlalchemy import String, desc, select
from sqlalchemy.dialects.postgresql import array
from sqlalchemy.orm import Session

from app.analysis import indicators as ind
from app.data import instruments, queries
from app.data.timeframes import duration
from app.models import (
    AppSetting,
    CandleRow,
    ConsensusReportRow,
    EconomicEventRow,
    JudgeVerdictRow,
    NewsItemRow,
    QuoteRow,
    SystemEvent,
)
from app.predictions import horizons


def _p(symbol: str, x: float) -> str:
    return instruments.fmt_price(symbol, x)


def _tag(symbol: str) -> str:
    """Prefix for alert titles of markets other than gold, so they can be told apart."""
    return "" if symbol == "XAUUSD" else f"{symbol}: "


def _page(symbol: str) -> str:
    return "/gold" if symbol == "XAUUSD" else f"/markets/{symbol}"


LOOKBACK = timedelta(hours=6)  # how far back a detector looks for events it has not alerted on yet
STRUCTURE_STATE_KEY = "alerts.structure_state"
NO_TRADE_GROUP = {"NO_TRADE", "NEUTRAL_WAIT"}
IMPORTANCE = {"high": ("high",), "medium": ("high", "medium")}


@dataclass
class Candidate:
    rule: str
    dedupe_key: str
    severity: str
    title: str
    occurred_at: datetime
    body: str = ""
    link: str | None = None
    instrument: str | None = None
    payload: dict = field(default_factory=dict)


def _n(x) -> str:
    return f"{float(x):g}"


def _label(decision: str | None) -> str:
    return (decision or "—").replace("_", " ")


def _bars(db: Session, symbol: str, tf: str, start: datetime, end: datetime) -> list[ind.Bar]:
    rows = db.scalars(
        select(CandleRow)
        .where(
            CandleRow.instrument == symbol,
            CandleRow.timeframe == tf,
            CandleRow.provider == queries.primary_provider(symbol),
            CandleRow.complete.is_(True),
            CandleRow.validation_status != "rejected",
            CandleRow.ts >= start,
            CandleRow.ts < end,
        )
        .order_by(CandleRow.ts)
    ).all()
    return [ind.Bar(r.ts, float(r.open), float(r.high), float(r.low), float(r.close)) for r in rows]


# ---------- economic announcements ----------


def economic_event(db: Session, symbol: str, now: datetime, cfg: dict) -> list[Candidate]:
    levels = IMPORTANCE[cfg["min_importance"]]
    lead = timedelta(minutes=cfg["lead_minutes"])
    rows = db.scalars(
        select(EconomicEventRow).where(
            EconomicEventRow.importance.in_(levels),
            EconomicEventRow.scheduled_at >= now - LOOKBACK,
            EconomicEventRow.scheduled_at <= now + lead,
        )
    ).all()
    out = []
    for e in rows:
        name = f"{e.country} {e.event}"
        if now <= e.scheduled_at:
            mins = max(0, round((e.scheduled_at - now).total_seconds() / 60))
            fc = f" Forecast {_n(e.forecast)}{e.unit or ''}." if e.forecast is not None else ""
            when = (
                ""
                if e.time_known
                else " The time is the standard release time for this kind of data, not confirmed for this release."
            )
            out.append(
                Candidate(
                    "economic_event",
                    f"econ:upcoming:{e.id}",
                    "warning",
                    f"{name} due in {mins} min ({e.importance} importance)",
                    now,
                    f"Scheduled release.{fc}{when} Expect volatility around the release.",
                    "/calendar",
                    payload={
                        "event_id": str(e.id),
                        "scheduled_at": e.scheduled_at.isoformat(),
                        "time_known": e.time_known,
                    },
                )
            )
        if e.actual is not None and e.scheduled_at <= now:
            vs = []
            if e.forecast is not None:
                vs.append(f"forecast {_n(e.forecast)}")
            if e.previous is not None:
                vs.append(f"previous {_n(e.previous)}")
            out.append(
                Candidate(
                    "economic_event",
                    f"econ:released:{e.id}",
                    "warning",
                    f"{name} released: {_n(e.actual)}{e.unit or ''}",
                    e.scheduled_at,
                    ("vs " + ", ".join(vs) + ".") if vs else "",
                    "/calendar",
                    payload={"event_id": str(e.id), "actual": float(e.actual)},
                )
            )
    return out


# ---------- breaking news ----------


def breaking_news(db: Session, symbol: str, now: datetime, cfg: dict) -> list[Candidate]:
    rows = db.scalars(
        select(NewsItemRow)
        .where(
            NewsItemRow.published_at >= now - timedelta(minutes=cfg["max_age_minutes"]),
            NewsItemRow.published_at <= now + timedelta(minutes=5),
            NewsItemRow.topics.op("&&")(array(cfg["topics"], type_=String)),
            NewsItemRow.validation_status != "rejected",
        )
        .order_by(desc(NewsItemRow.relevance), desc(NewsItemRow.published_at))
        .limit(cfg["max_per_scan"])
    ).all()
    return [
        Candidate(
            "breaking_news",
            f"news:{n.content_hash[:40]}",
            "warning",
            n.title[:300],
            n.published_at,
            f"{n.source} · topics: {', '.join(n.topics)}",
            "/news",
            payload={"news_id": str(n.id), "url": n.url, "topics": list(n.topics)},
        )
        for n in rows
    ]


# ---------- significant price moves ----------


def price_move(db: Session, symbol: str, now: datetime, cfg: dict) -> list[Candidate]:
    window = timedelta(minutes=cfg["window_minutes"])
    step = timedelta(minutes=5)
    bars = _bars(db, symbol, "M5", now - window - timedelta(minutes=30), now)
    if not bars or bars[-1].ts + step < now - timedelta(minutes=15):
        return []  # no fresh price: never alert on old data
    last = bars[-1]
    then = [b for b in bars if b.ts <= last.ts - window]
    if not then:
        return []
    ref = then[-1]
    pct = (last.close - ref.close) / ref.close * 100
    if abs(pct) < cfg["threshold_pct"]:
        return []
    up = pct > 0
    # At most one alert per direction per window.
    bucket = int(last.ts.timestamp() // window.total_seconds())
    mins = round((last.ts - ref.ts).total_seconds() / 60)
    return [
        Candidate(
            "price_move",
            f"move:{symbol}:{'up' if up else 'down'}:{cfg['window_minutes']}:{bucket}",
            "warning",
            f"{symbol} {'up' if up else 'down'} {abs(pct):.2f}% in {mins} min",
            last.ts + step,
            f"{_p(symbol, ref.close)} → {_p(symbol, last.close)} "
            f"({'+' if last.close >= ref.close else '-'}{_p(symbol, abs(last.close - ref.close))}), 5-minute closes.",
            _page(symbol),
            symbol,
            {"from": ref.close, "to": last.close, "pct": round(pct, 3), "minutes": mins},
        )
    ]


# ---------- market structure ----------


def structure_change(db: Session, symbol: str, now: datetime, cfg: dict) -> list[Candidate]:
    row = db.get(AppSetting, STRUCTURE_STATE_KEY)
    state = dict(row.value) if row and isinstance(row.value, dict) else {}
    out = []
    for tf in cfg["timeframes"]:
        span = duration(tf) * 200
        bars = _bars(db, symbol, tf, now - span, now)
        if len(bars) < 10:
            continue
        trend = ind.structure(bars)["trend"]
        key = f"{symbol}:{tf}"
        prev = state.get(key)
        last_ts = bars[-1].ts.isoformat()
        if prev and prev.get("trend") not in (None, "undetermined", trend) and trend != "undetermined":
            out.append(
                Candidate(
                    "structure_change",
                    f"structure:{symbol}:{tf}:{last_ts}:{trend}",
                    "info",
                    f"{symbol} {tf} structure changed: {prev['trend']} → {trend}",
                    bars[-1].ts + duration(tf),
                    "From the last two swing highs and lows (higher highs and lows = up, lower = down, mixed = range).",
                    _page(symbol),
                    symbol,
                    {"timeframe": tf, "from": prev["trend"], "to": trend},
                )
            )
        if trend != "undetermined":
            state[key] = {"trend": trend, "bar": last_ts}
    if row is None:
        db.add(AppSetting(key=STRUCTURE_STATE_KEY, value=state))
    else:
        row.value = state
    return out


# ---------- consensus ----------


def _reports(db: Session, symbol: str, now: datetime) -> list[ConsensusReportRow]:
    recent = db.scalars(
        select(ConsensusReportRow)
        .where(
            ConsensusReportRow.instrument == symbol,
            ConsensusReportRow.created_at >= now - LOOKBACK,
            ConsensusReportRow.created_at <= now,
        )
        .order_by(ConsensusReportRow.created_at)
    ).all()
    if not recent:
        return []
    before = db.scalars(
        select(ConsensusReportRow)
        .where(
            ConsensusReportRow.instrument == symbol,
            ConsensusReportRow.created_at < recent[0].created_at,
        )
        .order_by(desc(ConsensusReportRow.created_at))
        .limit(1)
    ).all()
    return list(before) + list(recent)


def consensus_change(db: Session, symbol: str, now: datetime, cfg: dict) -> list[Candidate]:
    rows = _reports(db, symbol, now)
    out = []
    for prev, cur in itertools.pairwise(rows):
        a, b = prev.decision, cur.decision
        if a == b or (cfg["ignore_no_trade_wait"] and a in NO_TRADE_GROUP and b in NO_TRADE_GROUP):
            continue
        why = (cur.veto_reasons or cur.no_trade_reasons or [""])[0]
        out.append(
            Candidate(
                "consensus_change",
                f"consensus:{cur.id}",
                "warning" if b not in NO_TRADE_GROUP else "info",
                f"{_tag(symbol)}Consensus changed: {_label(a)} → {_label(b)}",
                cur.created_at,
                (f"Team proposal {_label(cur.pre_veto_decision)}; risk {cur.risk_status}. " + why).strip(),
                "/consensus" if symbol == "XAUUSD" else _page(symbol),
                symbol,
                {"consensus_id": str(cur.id), "from": a, "to": b},
            )
        )
    return out


def high_disagreement(db: Session, symbol: str, now: datetime, cfg: dict) -> list[Candidate]:
    rows = db.scalars(
        select(ConsensusReportRow).where(
            ConsensusReportRow.instrument == symbol,
            ConsensusReportRow.created_at >= now - LOOKBACK,
            ConsensusReportRow.created_at <= now,
            ConsensusReportRow.disagreement >= cfg["threshold"],
        )
    ).all()
    return [
        Candidate(
            "high_disagreement",
            f"disagreement:{c.id}",
            "info",
            f"{_tag(symbol)}Analysts split: disagreement {c.disagreement:.2f}",
            c.created_at,
            f"Votes {c.bullish_pct:.0f}% bullish, {c.bearish_pct:.0f}% bearish, {c.neutral_pct:.0f}% neutral "
            f"({c.voters} voters). Decision: {_label(c.decision)}.",
            "/consensus" if symbol == "XAUUSD" else _page(symbol),
            symbol,
            {"consensus_id": str(c.id), "disagreement": c.disagreement},
        )
        for c in rows
    ]


# ---------- invalidated hypotheses ----------

_NUM = re.compile(r"(?<![\d.])(\d{1,3}(?:,\d{3})+|\d+)(\.\d+)?(?![\d.]*%)")


def invalidation_level(text: str, ref: float, bullish: bool) -> float | None:
    """The price level named in a free-text invalidation: the nearest number on the wrong side of the
    reference price (below it for a bullish call, above for a bearish one), within 15% of it."""
    levels = []
    for m in _NUM.finditer(text or ""):
        v = float(m.group(1).replace(",", "") + (m.group(2) or ""))
        if 0.85 * ref <= v <= 1.15 * ref and (v < ref if bullish else v > ref):
            levels.append(v)
    if not levels:
        return None
    return max(levels) if bullish else min(levels)


def invalidated(db: Session, symbol: str, now: datetime, cfg: dict) -> list[Candidate]:
    # Only Claude's current call: a newer verdict replaces the older one.
    v = db.scalars(
        select(JudgeVerdictRow)
        .where(
            JudgeVerdictRow.instrument == symbol,
            JudgeVerdictRow.status == "ok",
            JudgeVerdictRow.created_at <= now,
        )
        .order_by(desc(JudgeVerdictRow.created_at))
        .limit(1)
    ).first()
    if v is None or v.direction not in ("BULLISH", "BEARISH"):
        return []
    code, ends = horizons.check_at(v.created_at, (v.verdict or {}).get("horizon"))
    bars = _bars(db, symbol, "M5", v.created_at - timedelta(minutes=30), min(now, ends))
    before = [b for b in bars if b.ts + timedelta(minutes=5) <= v.created_at]
    after = [b for b in bars if b.ts >= v.created_at]
    if not before or not after:
        return []
    ref = before[-1].close
    bullish = v.direction == "BULLISH"
    text = (v.verdict or {}).get("invalidation") or ""
    level, source = invalidation_level(text, ref, bullish), "its stated invalidation"
    if level is None:
        plan = db.scalars(
            select(ConsensusReportRow.trade_plan).where(ConsensusReportRow.run_id == v.run_id)
        ).first()
        if plan and plan.get("side") == ("long" if bullish else "short") and plan.get("stop") is not None:
            level, source = float(plan["stop"]), "the trade plan's stop"
    if level is None:
        return []
    hit = next((b for b in after if (b.close < level if bullish else b.close > level)), None)
    if hit is None:
        return []
    return [
        Candidate(
            "invalidated",
            f"invalidated:{v.id}",
            "critical",
            f"{_tag(symbol)}Claude's {v.direction.lower()} call is invalidated: {_p(symbol, hit.close)} closed "
            f"{'below' if bullish else 'above'} {_p(symbol, level)}",
            hit.ts + timedelta(minutes=5),
            f"Level from {source}: “{text[:200]}”. Call made {v.created_at:%Y-%m-%d %H:%M} UTC at {_p(symbol, ref)} "
            f"for {horizons.LABEL.get(code, code)}.",
            "/consensus" if symbol == "XAUUSD" else _page(symbol),
            symbol,
            {"verdict_id": str(v.id), "level": level, "level_source": source, "close": hit.close},
        )
    ]


# ---------- paper trading ----------


def paper_trade(db: Session, symbol: str, now: datetime, cfg: dict) -> list[Candidate]:
    types = ["paper.entry", "paper.exit"] + (["paper.rejected"] if cfg["include_rejected"] else [])
    rows = db.scalars(
        select(SystemEvent).where(
            SystemEvent.source == "paper",
            SystemEvent.event_type.in_(types),
            SystemEvent.occurred_at >= now - LOOKBACK,
            SystemEvent.occurred_at <= now,
        )
    ).all()
    return [
        Candidate(
            "paper_trade",
            f"paper:{e.id}",
            "warning" if e.event_type == "paper.rejected" else "info",
            e.message,
            e.occurred_at,
            "",
            "/paper",
            symbol,
            {"event_type": e.event_type, **{k: v for k, v in (e.payload or {}).items() if k.endswith("_id")}},
        )
        for e in rows
    ]


# ---------- stalled feeds and workers ----------

FEED_HINT = {
    "mt5": "Check that MetaTrader 5 is open and logged in, and that the bridge window "
    "(scripts\\mt5-bridge.ps1) is still running. Live Markets > Check bridge shows what the HQ sees.",
    "binance": "Binance public data could not be reached (network, or a regional block).",
    "twelvedata": "Check the Twelve Data key and credits on the Overview's data providers panel.",
    "oanda": "Check the OANDA token on the Overview's data providers panel.",
}
WATCHED_WORKERS = ("market", "news", "paper", "agents")


def _heartbeats() -> dict:
    import json

    import redis

    from app.core.config import get_settings

    r = redis.Redis.from_url(get_settings().redis_url, socket_timeout=2)
    out: dict = {q: r.get(f"hq:lastseen:{q}") for q in WATCHED_WORKERS}
    out = {q: (v.decode() if v else None) for q, v in out.items()}
    busy = r.get("hq:busy:agents")
    out["_busy_agents"] = json.loads(busy) if busy else None
    return out


def data_feed(db: Session, symbol: str, now: datetime, cfg: dict) -> list[Candidate]:
    """Runs once per scan (with gold) over every switched-on market and the background workers. A market's
    feed counts as stalled only if the market has been open for the whole allowed age; providers without
    a key are skipped (the Overview already says they are not set up)."""
    from app.core.config import get_settings
    from app.data import market_hours, markets, status

    if not get_settings().data_sync_enabled:
        return []
    out = []
    max_age = timedelta(minutes=cfg["max_quote_age_minutes"])
    configured = status.configured_map()
    for sym in markets.enabled(db):
        provider = queries.primary_provider(sym)
        ac = instruments.get(sym).asset_class
        if not configured.get(provider, False):
            continue
        if not (market_hours.is_open(ac, now) and market_hours.is_open(ac, now - max_age)):
            continue
        last = db.scalars(
            select(QuoteRow.ts)
            .where(QuoteRow.instrument == sym, QuoteRow.provider == provider, QuoteRow.ts <= now)
            .order_by(desc(QuoteRow.ts))
            .limit(1)
        ).first()
        if last is not None and now - last <= max_age:
            continue
        ago = (
            "no price stored yet"
            if last is None
            else f"last price {round((now - last).total_seconds() / 60)} min ago"
        )
        out.append(
            Candidate(
                "data_feed",
                # One alert per stall; a feed that never delivered alerts at most once a day.
                f"feed:{sym}:{provider}:{last.isoformat() if last else f'none:{now:%Y-%m-%d}'}",
                "warning",
                f"{sym} prices stopped ({provider}): {ago}",
                now,
                f"The market is open but no new {sym} price has arrived for over {cfg['max_quote_age_minutes']} "
                f"min. Analyses and paper trades for {sym} wait until prices are fresh. "
                + FEED_HINT.get(provider, ""),
                "/markets",
                sym,
                {"provider": provider, "last_quote": last.isoformat() if last else None},
            )
        )
    try:
        beats = _heartbeats()
    except Exception:  # noqa: BLE001 - Redis down shows up elsewhere (health checks); never fail the scan
        return out
    silent = timedelta(minutes=cfg["max_worker_silence_minutes"])
    for q in WATCHED_WORKERS:
        if q == "agents" and beats.get("_busy_agents"):
            continue  # a long analysis run keeps the agents worker from answering heartbeats
        if not beats.get(q):
            continue  # never seen yet (fresh install or just upgraded): nothing to compare against
        at = datetime.fromisoformat(beats[q])
        if now - at <= silent:
            continue
        out.append(
            Candidate(
                "data_feed",
                f"worker:{q}:{at.isoformat()}",
                "warning",
                f"The {q} worker has stopped reporting",
                now,
                f"Last heartbeat {fmt_ago(now - at)} ago. Its jobs are not running. Restart it with: docker compose restart {WORKER_SERVICE[q]}",
                "/",
                None,
                {"worker": q, "last_heartbeat": at.isoformat()},
            )
        )
    return out


WORKER_SERVICE = {
    "market": "market-data-worker",
    "news": "news-worker",
    "paper": "paper-trading-worker",
    "agents": "agent-orchestrator",
}


def fmt_ago(d: timedelta) -> str:
    m = int(d.total_seconds() // 60)
    return f"{m} min" if m < 120 else f"{m // 60} h"


DETECTORS: dict[str, Callable[[Session, str, datetime, dict], list[Candidate]]] = {
    "economic_event": economic_event,
    "breaking_news": breaking_news,
    "price_move": price_move,
    "structure_change": structure_change,
    "consensus_change": consensus_change,
    "high_disagreement": high_disagreement,
    "invalidated": invalidated,
    "paper_trade": paper_trade,
    "data_feed": data_feed,
}
