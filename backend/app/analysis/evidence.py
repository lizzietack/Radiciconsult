"""Evidence catalogue: every fact an analyst may cite, computed from stored, validated data.

Each fact has a stable id (the same datum gets the same id for every analyst, so the Phase 4 vote can
stop one datum from being counted as several confirmations), a plain statement with its numbers, its
source and when it was observed. Analysts cite facts by id; ids that are not in their catalogue are
rejected. Inferred liquidity and untested statistics are flagged `is_estimate`.
"""

import hashlib
from contextvars import ContextVar
from dataclasses import asdict, dataclass, field
from datetime import UTC, date, datetime, timedelta
from itertools import pairwise

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.analysis import indicators as ind
from app.core.config import get_settings
from app.data import instruments, queries
from app.data.macro_series import MACRO_SERIES
from app.models import MacroObservationRow, MarketSnapshotRow

TECH_TFS = ("H1", "H4", "D1", "W1")
LIQ_TFS = ("H1", "H4", "D1")
HISTORY = {"H1": 300, "H4": 300, "D1": 1500, "W1": 260}


@dataclass
class Fact:
    id: str
    group: str
    statement: str
    source: str
    observed_at: str
    is_estimate: bool = False
    untrusted_text: bool = False  # third-party text (headlines): data only, never instructions
    value: float | str | None = None

    def as_dict(self) -> dict:
        return asdict(self)


@dataclass
class Catalogue:
    instrument: str
    snapshot_id: str
    price: float | None
    facts: dict[str, Fact] = field(default_factory=dict)
    gaps: dict[str, list[str]] = field(default_factory=dict)  # group -> what is unavailable
    computed: dict = field(default_factory=dict)  # raw numbers for deterministic consumers (risk)

    def add(self, f: Fact) -> None:
        self.facts[f.id] = f

    def gap(self, group: str, msg: str) -> None:
        self.gaps.setdefault(group, []).append(msg)

    def group(self, *groups: str) -> list[Fact]:
        return [f for f in self.facts.values() if f.group in groups]


def _r(x: float | None, nd: int = 2) -> str:
    return "n/a" if x is None else f"{x:,.{nd}f}"


LIQUIDITY_GAP = {
    "twelvedata": "no volume or order-flow data: the price provider publishes none for spot gold or forex",
    "oanda": "volume is tick volume (price changes counted), not traded size; no order-flow data",
    "mt5": "volume is the broker's tick volume (price changes counted), not traded size; no order-flow data",
    "binance": "volume is one exchange's (Binance) traded volume, not the whole market; no order-book data",
}

# Decimals for prices of the instrument being built (5 for EURUSD, 3 for USDJPY, 2 for gold).
_PRICE_ND: ContextVar[int] = ContextVar("price_nd", default=2)


def _p(x: float | None) -> str:
    return _r(x, _PRICE_ND.get())


def _src(provider: str, tf: str) -> str:
    return f"{provider} {tf} candles"


# ---------- price / technical / liquidity ----------


def _price(cat: Catalogue, snap: MarketSnapshotRow, db: Session) -> None:
    q = snap.payload.get("quote")
    if q:
        kind = "last traded price" if q.get("quote_type") == "last" else "mid price"
        cat.add(
            Fact(
                "price:last",
                "price",
                f"{cat.instrument} {kind} {_p(q['mid'])} at {q['ts'][:16]} UTC",
                f"{q['provider']} quote",
                q["ts"],
                value=q["mid"],
            )
        )
    else:
        cat.gap("price", "no current quote")
    dc = queries.daily_change(db, cat.instrument)
    if dc:
        cat.add(
            Fact(
                "price:day_change",
                "price",
                f"Day change {dc['change']:+.2f} ({dc['change_pct']:+.2f}%) from previous close "
                f"{_p(dc['prev_close'])}; day range {_p(dc['day_low'])}-{_p(dc['day_high'])}",
                "daily candles",
                dc["as_of"],
                value=dc["change_pct"],
            )
        )


def _technical(cat: Catalogue, tf: str, data: dict, bars: list[ind.Bar]) -> None:
    if len(bars) < 30:
        cat.gap("technical", f"{tf}: only {len(bars)} completed bars stored")
        return
    src, at = _src(data["provider"], tf), bars[-1].ts
    closes = [b.close for b in bars]
    last = closes[-1]
    a = ind.atr(bars)
    cat.computed[f"atr_{tf}"] = a
    for n in (20, 50, 200):
        e = ind.ema(closes, n)
        if e is None:
            continue
        cat.add(
            Fact(
                f"tech:{tf}:ema{n}",
                "technical",
                f"{tf} close {_p(last)} is {'above' if last > e else 'below'} EMA{n} {_p(e)} "
                f"({(last / e - 1) * 100:+.2f}%)",
                src,
                at,
                value=e,
            )
        )
    r = ind.rsi(closes)
    if r is not None:
        zone = "overbought (>70)" if r > 70 else "oversold (<30)" if r < 30 else "neutral zone"
        cat.add(Fact(f"tech:{tf}:rsi14", "technical", f"{tf} RSI(14) {r:.1f}, {zone}", src, at, value=r))
    m = ind.macd(closes)
    if m:
        cross = ""
        if m["prev_histogram"] is not None and (m["prev_histogram"] > 0) != (m["histogram"] > 0):
            cross = "; histogram changed sign on the last bar"
        cat.add(
            Fact(
                f"tech:{tf}:macd",
                "technical",
                f"{tf} MACD(12,26,9) line {_p(m['macd'])} vs signal {_p(m['signal'])}, histogram "
                f"{m['histogram']:+.2f}{cross}",
                src,
                at,
                value=m["histogram"],
            )
        )
    if a is not None:
        cat.add(
            Fact(
                f"tech:{tf}:atr14",
                "technical",
                f"{tf} ATR(14) {_p(a)} ({a / last * 100:.2f}% of price)",
                src,
                at,
                value=a,
            )
        )
    st = ind.structure(bars)
    if st["trend"] != "undetermined":
        hs = " -> ".join(_p(h["price"]) for h in st["last_highs"])
        ls = " -> ".join(_p(x["price"]) for x in st["last_lows"])
        cat.add(
            Fact(
                f"tech:{tf}:structure",
                "technical",
                f"{tf} market structure: {st['trend']} (last swing highs {hs}; last swing lows {ls})",
                src,
                at,
                value=st["trend"],
            )
        )
    lv = ind.levels(bars[-150:], cat.price or last, tolerance=(a or last * 0.002) * 0.5)
    cat.computed[f"levels_{tf}"] = lv
    for side in ("support", "resistance"):
        if lv[side]:
            pts = ", ".join(f"{_p(x['price'])} ({x['touches']}x)" for x in lv[side])
            cat.add(
                Fact(
                    f"tech:{tf}:{side}",
                    "technical",
                    f"{tf} nearest swing {side} (touches): {pts}",
                    src,
                    at,
                    value=lv[side][0]["price"],
                )
            )
    pat = ind.candle_pattern(bars)
    if pat:
        cat.add(
            Fact(
                f"tech:{tf}:pattern",
                "technical",
                f"{tf} last completed bar: {pat.replace('_', ' ')}",
                src,
                at,
                value=pat,
            )
        )
    bo = ind.breakout(bars)
    if bo:
        cat.add(
            Fact(
                f"tech:{tf}:breakout",
                "technical",
                f"{tf} last bar vs prior 20-bar range {_p(bo['range_low'])}-{_p(bo['range_high'])}: "
                f"{bo['kind'].replace('_', ' ')}",
                src,
                at,
                value=bo["kind"],
            )
        )
    if tf == "D1":
        fib = ind.fibonacci(bars[-60:])
        if fib:
            lvls = ", ".join(f"{k} {_p(v)}" for k, v in fib["levels"].items())
            cat.add(
                Fact(
                    "tech:D1:fib60",
                    "technical",
                    f"D1 60-bar swing {fib['swing']} {_p(fib['low'])}-{_p(fib['high'])}; retracements: {lvls}",
                    src,
                    at,
                )
            )


def _liquidity(cat: Catalogue, tf: str, data: dict, bars: list[ind.Bar]) -> None:
    if len(bars) < 30:
        return
    src, at = _src(data["provider"], tf) + " (inferred from price only)", bars[-1].ts
    a = cat.computed.get(f"atr_{tf}") or ind.atr(bars)
    tol = (a or bars[-1].close * 0.002) * 0.1
    eq = ind.equal_levels(bars[-120:], tol)
    for key, label in (("equal_highs", "equal highs"), ("equal_lows", "equal lows")):
        if eq[key]:
            pts = ", ".join(_p(x["price"]) for x in eq[key][-3:])
            cat.add(
                Fact(
                    f"liq:{tf}:{key}",
                    "liquidity",
                    f"{tf} {label} (resting-liquidity estimate) near {pts}",
                    src,
                    at,
                    True,
                )
            )
    sw = ind.sweep(bars)
    if sw:
        cat.add(
            Fact(
                f"liq:{tf}:sweep",
                "liquidity",
                f"{tf} last bar swept the swing {sw['kind'].split('_')[-1]} at {_p(sw['level'])} and closed back inside",
                src,
                at,
                True,
            )
        )
    for i, g in enumerate(ind.fair_value_gaps(bars)):
        cat.add(
            Fact(
                f"liq:{tf}:fvg{i + 1}",
                "liquidity",
                f"{tf} unfilled {g['kind']} fair value gap {_p(g['low'])}-{_p(g['high'])} (formed {g['ts'][:16]})",
                src,
                at,
                True,
            )
        )
    for i, d in enumerate(ind.displacement(bars, a)):
        ob = d["order_block"]
        obs = f"; candidate order block {_p(ob['low'])}-{_p(ob['high'])}" if ob else ""
        cat.add(
            Fact(
                f"liq:{tf}:disp{i + 1}",
                "liquidity",
                f"{tf} displacement {d['direction']} at {d['ts'][:16]} (body {_p(d['body'])} > 1.5x ATR){obs}",
                src,
                at,
                True,
            )
        )


# ---------- quantitative ----------


def _quant(cat: Catalogue, d1: list[ind.Bar], h4: list[ind.Bar], src: str) -> None:
    if len(d1) < 61:
        cat.gap("quant", f"only {len(d1)} daily bars: statistics need at least 61")
        return
    closes = [b.close for b in d1]
    at = d1[-1].ts
    for n in (20, 60):
        v = ind.realised_vol(closes, n)
        cat.add(
            Fact(
                f"quant:vol{n}d",
                "quant",
                f"Realised volatility {n}d (annualised) {_r(v, 1)}%",
                src,
                at,
                value=v,
            )
        )
    z = ind.zscore(closes, 20)
    cat.add(Fact("quant:z20", "quant", f"Daily close z-score vs 20-day mean: {_r(z)}", src, at, value=z))
    for tf, bars in (("D1", d1), ("H4", h4)):
        p = ind.atr_percentile(bars)
        if p is not None:
            cat.computed[f"atr_pct_{tf}"] = p
            cat.add(
                Fact(
                    f"quant:{tf}:atr_pct",
                    "quant",
                    f"{tf} ATR(14) is at the {p:.0f}th percentile of the last 100 bars",
                    src,
                    at,
                    value=p,
                )
            )
    rets = ind.log_returns(closes)
    r20 = (closes[-1] / closes[-21] - 1) * 100
    cat.add(Fact("quant:ret20d", "quant", f"20-day return {r20:+.2f}%", src, at, value=r20))
    worst = sorted((closes[i + 5] / closes[i] - 1) * 100 for i in range(len(closes) - 5))
    if len(worst) >= 100:
        p5, p95 = worst[int(0.05 * len(worst))], worst[int(0.95 * len(worst))]
        cat.computed["ret5d_p5"], cat.computed["ret5d_p95"] = p5, p95
        cat.add(
            Fact(
                "quant:ret5d_dist",
                "quant",
                f"5-day returns over {len(worst)} windows: 5th percentile {p5:+.2f}%, 95th percentile {p95:+.2f}%",
                src,
                at,
                value=p5,
            )
        )
    rsis = [ind.rsi(closes[: i + 1]) for i in range(len(closes))]
    hi20 = [i >= 20 and closes[i] > max(closes[i - 20 : i]) for i in range(len(closes))]
    conds = {
        "rsi_lt30": ("D1 RSI(14) below 30", [r is not None and r < 30 for r in rsis]),
        "rsi_gt70": ("D1 RSI(14) above 70", [r is not None and r > 70 for r in rsis]),
        "close_gt_20d_high": ("a close above the prior 20-day high", hi20),
    }
    cur = {
        "rsi_lt30": rsis[-1] is not None and rsis[-1] < 30,
        "rsi_gt70": rsis[-1] is not None and rsis[-1] > 70,
        "close_gt_20d_high": hi20[-1],
    }
    for key, (label, sig) in conds.items():
        st = ind.forward_returns_after(closes, sig, 5)
        if not st:
            continue
        now = " (condition is true now)" if cur[key] else ""
        cat.add(
            Fact(
                f"quant:after_{key}",
                "quant",
                f"After {label}{now}: next 5 days mean {st['mean_pct']:+.2f}%, up {st['hit_rate_up'] * 100:.0f}% "
                f"of the time, n={st['n']}, t={_r(st['t_stat'])}: {st['status'].replace('_', ' ')}",
                f"{src}, {len(closes)} daily bars",
                at,
                is_estimate=st["status"] == "hypothesis",
                value=st["mean_pct"],
            )
        )
    cat.computed["daily_log_returns"] = list(zip([b.ts[:10] for b in d1[1:]], rets, strict=False))


# ---------- macro / intermarket ----------


def _macro_history(db: Session, sid: str, since: date) -> list[tuple[date, float]]:
    rows = db.execute(
        select(MacroObservationRow.obs_date, MacroObservationRow.value)
        .where(
            MacroObservationRow.series_id == sid,
            MacroObservationRow.value.is_not(None),
            MacroObservationRow.obs_date >= since,
        )
        .order_by(MacroObservationRow.obs_date)
    ).all()
    return [(d, float(v)) for d, v in rows]


def _macro(cat: Catalogue, db: Session) -> dict[str, list[tuple[date, float]]]:
    today = datetime.now(UTC).date()
    hist: dict[str, list[tuple[date, float]]] = {}
    for sid, meta in MACRO_SERIES.items():
        h = _macro_history(db, sid, today - timedelta(days=500))
        if not h:
            cat.gap("macro", f"{sid} ({meta['name']}) not stored")
            continue
        hist[sid] = h
        d, v = h[-1]
        src = f"FRED {sid}"
        if meta["frequency"] == "daily":
            prev = h[-2][1] if len(h) > 1 else None
            back = h[-21][1] if len(h) > 20 else None
            unit = " pp" if meta["unit"] == "%" else ""
            stmt = f"{meta['name']} {v:.2f}{'%' if meta['unit'] == '%' else ''} on {d}"
            if prev is not None:
                stmt += f"; 1-obs change {v - prev:+.2f}{unit}"
            if back is not None:
                stmt += f"; 20-obs change {v - back:+.2f}{unit}"
            cat.add(Fact(f"macro:{sid}", "macro", stmt, src, d.isoformat(), value=v))
        else:
            stmt = f"{meta['name']} {v:,.1f} for {d:%b %Y}"
            if sid in ("CPIAUCSL", "PCEPI") and len(h) >= 13:
                yoy = (v / h[-13][1] - 1) * 100
                prev_yoy = (h[-2][1] / h[-14][1] - 1) * 100 if len(h) >= 14 else None
                stmt += f"; year-on-year {yoy:.2f}%" + (f" (prior month {prev_yoy:.2f}%)" if prev_yoy else "")
            elif sid == "PAYEMS" and len(h) >= 2:
                stmt += f"; monthly change {v - h[-2][1]:+,.0f}k jobs"
            elif sid == "UNRATE" and len(h) >= 2:
                stmt = f"Unemployment rate {v:.1f}% for {d:%b %Y} (prior {h[-2][1]:.1f}%)"
            cat.add(Fact(f"macro:{sid}", "macro", stmt, src, d.isoformat(), value=v))
    return hist


def _intermarket(cat: Catalogue, hist: dict[str, list[tuple[date, float]]]) -> None:
    name = instruments.get(cat.instrument).display_name.split(" / ")[0]
    gold = dict(cat.computed.get("daily_log_returns", []))  # this instrument's daily returns
    if not gold:
        cat.gap("intermarket", f"no daily {name} returns for correlations")
        return
    labels = {
        "DFII10": "10Y real yield",
        "DGS10": "10Y nominal yield",
        "DTWEXBGS": "broad dollar index (DXY proxy)",
    }
    for sid, label in labels.items():
        h = hist.get(sid)
        if not h or len(h) < 30:
            cat.gap("intermarket", f"{label}: not enough history for correlation")
            continue
        chg = {d.isoformat(): b - a for (_, a), (d, b) in pairwise(h)}
        common = sorted(set(chg) & set(gold))
        out = {}
        for n in (20, 60):
            days = common[-n:]
            if len(days) >= n * 0.8:
                out[n] = ind.correlation([gold[d] for d in days], [chg[d] for d in days])
        if not out:
            continue
        stmt = (
            f"Correlation of daily {cat.instrument} returns with daily changes in the {label}: "
            + ", ".join(f"{n}d {_r(c)}" for n, c in out.items())
        )
        if (
            20 in out
            and 60 in out
            and out[20] is not None
            and out[60] is not None
            and abs(out[20] - out[60]) >= 0.3
        ):
            stmt += " (the relationship has shifted recently)"
        cat.add(
            Fact(
                f"inter:corr_{sid}",
                "intermarket",
                stmt,
                f"FRED {sid} + {cat.instrument} D1 candles",
                common[-1],
                value=out.get(60),
            )
        )
    cat.gap(
        "intermarket",
        "equity indices are not synced, and other markets' prices are not given to this analysis",
    )
    cat.gap("intermarket", "ICE DXY is not available; the Fed broad dollar index is used as a proxy")


# ---------- events / news / sentiment ----------


def _events(cat: Catalogue, db: Session) -> None:
    now = datetime.now(UTC)
    evs = queries.events(db, now - timedelta(hours=1), now + timedelta(days=7), "high")
    if not evs:
        cat.gap("events", "no high-impact events stored for the next 7 days")
    hrs_next = None
    for e in evs[:8]:
        when = datetime.fromisoformat(e["scheduled_at"])
        hrs = (when - now).total_seconds() / 3600
        if hrs_next is None and hrs > -1:
            hrs_next = hrs
        t = (
            f"{e['scheduled_at'][:16]} UTC"
            if e["time_known"]
            else f"{e['scheduled_at'][:16]} UTC (the source gives the date; this is the standard release time)"
        )
        nums = ", ".join(f"{k} {e[k]}" for k in ("forecast", "previous", "actual") if e[k] is not None)
        cid = "event:" + hashlib.sha1(f"{e['event']}|{e['scheduled_at']}".encode()).hexdigest()[:8]
        cat.add(
            Fact(
                cid,
                "events",
                f"High-impact {e['country']} event: {e['event']} at {t} (in {hrs:.0f} h){'; ' + nums if nums else ''}",
                f"{e['provider']} calendar",
                e["scheduled_at"],
                value=hrs,
            )
        )
    cat.computed["hours_to_next_high_impact"] = hrs_next


def _news(cat: Catalogue, snap: MarketSnapshotRow, db: Session) -> None:
    from app.data.news_rules import MARKET_TOPICS

    want = set(MARKET_TOPICS.get(instruments.get(cat.instrument).asset_class, ()))
    pool = queries.news(db, limit=60, min_relevance=1)
    # Headlines on this market's topics first, then the rest; newest first within each group.
    matched = [n for n in pool if want & set(n["topics"])]
    items = (matched + [n for n in pool if n not in matched])[:20]
    if not items:
        cat.gap("news", "no relevant headlines stored")
        return
    now = datetime.now(UTC)
    for n in items:
        age = (now - datetime.fromisoformat(n["published_at"])).total_seconds() / 3600
        cat.add(
            Fact(
                f"news:{n['id'][:8]}",
                "news",
                f"Headline ({age:.0f} h old, topics: {', '.join(n['topics']) or 'none'}): {n['title'][:240]}",
                f"{n['source']} {n['url']}",
                n["published_at"],
                untrusted_text=True,
            )
        )
    recent = [n for n in items if (now - datetime.fromisoformat(n["published_at"])) < timedelta(hours=24)]
    counts: dict[str, int] = {}
    for n in recent:
        for t in n["topics"]:
            counts[t] = counts.get(t, 0) + 1
    if recent:
        cat.add(
            Fact(
                "sent:topic_counts_24h",
                "sentiment",
                f"{len(recent)} relevant headlines in 24 h; by keyword topic: "
                + ", ".join(f"{k} {v}" for k, v in sorted(counts.items(), key=lambda x: -x[1])),
                "stored headlines (keyword tagging, not a sentiment model)",
                now.isoformat(),
                value=len(recent),
            )
        )


def _sentiment(cat: Catalogue) -> None:
    for sid, fid, label in (
        ("T10YIE", "macro:T10YIE", "inflation expectations"),
        ("DFII10", "macro:DFII10", "real yields"),
    ):
        if fid not in cat.facts:
            cat.gap("sentiment", f"{label} unavailable")
    cat.gap("sentiment", "no retail positioning data (no provider configured)")
    cat.gap("sentiment", "no institutional positioning (COT) or options data (no provider configured)")
    cat.gap("sentiment", "no volatility index (GVZ/VIX) feed configured")


def quality_ok(status: str) -> bool:
    """Whether a snapshot's validation status meets RISK_MIN_DATA_QUALITY."""
    allowed = {"valid"} if get_settings().risk_min_data_quality == "valid" else {"valid", "warning"}
    return status in allowed


def risk_legs(price: float, atr_h4: float, levels_h4: dict, stop_atr_multiple: float) -> dict:
    """Stop, target and reward:risk for each side (pure; also used by the backtest).

    Stop: stop_atr_multiple x H4 ATR from the price. Target: the nearest H4 resistance (long) or support
    (short); reward:risk is None when there is no such level."""
    stop = stop_atr_multiple * atr_h4
    res = levels_h4["resistance"][0]["price"] if levels_h4.get("resistance") else None
    sup = levels_h4["support"][0]["price"] if levels_h4.get("support") else None
    return {
        "stop_distance": stop,
        "long": {"stop": price - stop, "target": res, "rr": (res - price) / stop if res else None},
        "short": {"stop": price + stop, "target": sup, "rr": (price - sup) / stop if sup else None},
    }


def _risk(cat: Catalogue, snap: MarketSnapshotRow) -> None:
    """Deterministic risk numbers. The Risk Officer's model only explains them."""
    s = get_settings()
    price = cat.price
    a = cat.computed.get("atr_H4")
    if price is None or a is None:
        cat.gap("risk", "no price or H4 ATR: risk cannot be sized")
        return
    lv = cat.computed.get("levels_H4") or {"support": [], "resistance": []}
    legs = risk_legs(price, a, lv, s.risk_stop_atr_multiple)
    stop, res, sup = legs["stop_distance"], legs["long"]["target"], legs["short"]["target"]
    rr_long, rr_short = legs["long"]["rr"], legs["short"]["rr"]
    risk_usd = s.paper_reference_equity * s.risk_per_trade_pct / 100
    inst = instruments.get(cat.instrument)
    unit = inst.contract.unit if inst.contract else "units"
    fx = instruments.usd_per_quote(cat.instrument, price)  # quote currency -> USD (1 unless USD/XXX)
    oz = risk_usd / (stop * fx)  # quantity in `unit` (ounces for gold)
    hrs = cat.computed.get("hours_to_next_high_impact")
    atr_pct = cat.computed.get("atr_pct_H4")
    p5 = cat.computed.get("ret5d_p5")
    m = {
        "price": price,
        "atr_h4": a,
        "stop_distance": stop,
        "long": legs["long"],
        "short": legs["short"],
        "risk_usd": risk_usd,
        "position_oz": oz,  # the quantity, in `unit` (the name is kept from the gold-only version)
        "unit": unit,
        "notional_usd": oz * price * fx,
        "leverage": oz * price * fx / s.paper_reference_equity,
        "hours_to_next_high_impact": hrs,
        "atr_percentile_h4": atr_pct,
        "ret5d_p5": p5,
    }
    rules = []
    if not quality_ok(snap.validation_status):
        rules.append(
            f"data quality is '{snap.validation_status}', below the minimum '{s.risk_min_data_quality}'"
        )
    if hrs is not None and hrs <= s.risk_event_blackout_hours:
        when = f"{-hrs:.1f} h ago" if hrs < 0 else f"in {hrs:.1f} h"
        rules.append(f"high-impact event {when} (blackout {s.risk_event_blackout_hours} h)")
    best = max((x for x in (rr_long, rr_short) if x is not None), default=None)
    if best is None or best < s.risk_min_rr:
        rules.append(f"best reward:risk {_r(best)} is below the minimum {s.risk_min_rr}")
    if atr_pct is not None and atr_pct >= 95:
        rules.append(f"H4 volatility at the {atr_pct:.0f}th percentile")
    m["veto_conditions"] = rules
    m["risk_status"] = "veto_conditions_present" if rules else "within_limits"
    cat.computed["risk"] = m
    at = snap.payload.get("as_of", datetime.now(UTC).isoformat())
    src = "risk engine (deterministic)"
    cat.add(
        Fact(
            "risk:stop",
            "risk",
            f"Stop distance {s.risk_stop_atr_multiple}x H4 ATR = {_p(stop)} ({stop / price * 100:.2f}% of price)",
            src,
            at,
            value=stop,
        )
    )
    cat.add(
        Fact(
            "risk:rr_long",
            "risk",
            f"Long: stop {_p(price - stop)}, target = nearest H4 resistance {_p(res)}, reward:risk {_r(rr_long)}",
            src,
            at,
            value=rr_long,
        )
    )
    cat.add(
        Fact(
            "risk:rr_short",
            "risk",
            f"Short: stop {_p(price + stop)}, target = nearest H4 support {_p(sup)}, reward:risk {_r(rr_short)}",
            src,
            at,
            value=rr_short,
        )
    )
    cat.add(
        Fact(
            "risk:size",
            "risk",
            f"Risking {s.risk_per_trade_pct}% of a {s.paper_reference_equity:,.0f} USD paper account = {risk_usd:,.0f} USD: "
            f"{oz:,.{4 if oz < 10 else 0}f} {unit}, notional {oz * price * fx:,.0f} USD ({m['leverage']:.1f}x)",
            src,
            at,
            value=oz,
        )
    )
    if p5 is not None:
        cat.add(
            Fact(
                "risk:drawdown5d",
                "risk",
                f"Historical 5-day adverse move (5th percentile) {p5:+.2f}%, about {abs(p5) / 100 * oz * price * fx:,.0f} USD on this size",
                src,
                at,
                value=p5,
            )
        )
    cat.add(
        Fact(
            "risk:exposure",
            "risk",
            "No open paper positions: correlated exposure is zero (the paper engine arrives in Phase 6)",
            src,
            at,
        )
    )
    cat.add(
        Fact(
            "risk:rules",
            "risk",
            "Veto conditions present: " + "; ".join(rules)
            if rules
            else "No veto condition is triggered by the configured rules",
            src,
            at,
            value=m["risk_status"],
        )
    )


def build(db: Session, snap: MarketSnapshotRow) -> Catalogue:
    q = snap.payload.get("quote")
    cat = Catalogue(snap.instrument, str(snap.id), q["mid"] if q else None)
    inst = instruments.get(snap.instrument)
    _PRICE_ND.set(inst.price_decimals)
    _price(cat, snap, db)
    bars: dict[str, list[ind.Bar]] = {}
    provider = None
    for tf in sorted(set(TECH_TFS) | set(LIQ_TFS), key=TECH_TFS.index):
        data = queries.candles(db, snap.instrument, tf, limit=HISTORY[tf])
        provider = data["provider"]
        bars[tf] = ind.bars_from(data["candles"])
        if cat.price is None and bars[tf]:
            cat.price = bars[tf][-1].close
        _technical(cat, tf, data, bars[tf])
        if tf in LIQ_TFS:
            _liquidity(cat, tf, data, bars[tf])
    cat.gap("liquidity", LIQUIDITY_GAP.get(provider or "", LIQUIDITY_GAP["twelvedata"]))
    _quant(cat, bars["D1"], bars["H4"], f"{provider} D1 candles")
    hist = _macro(cat, db)
    _intermarket(cat, hist)
    _events(cat, db)
    _news(cat, snap, db)
    _sentiment(cat)
    _risk(cat, snap)
    return cat
