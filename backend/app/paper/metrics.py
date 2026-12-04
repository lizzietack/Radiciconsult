"""Performance metrics from closed paper positions (pure)."""


def equity_curve(start_balance: float, start_at: str, closed: list[dict]) -> list[dict]:
    """Balance after each closed trade, in closing order, starting from the account's creation."""
    pts = [{"at": start_at, "equity": round(start_balance, 2)}]
    bal = start_balance
    for p in sorted(closed, key=lambda p: p["closed_at"]):
        bal += p["net_pnl"]
        pts.append({"at": p["closed_at"], "equity": round(bal, 2)})
    return pts


def drawdown(curve: list[dict]) -> dict:
    """Largest fall from a running peak, in USD and as a percentage of that peak; and the current one."""
    peak, max_usd, max_pct = None, 0.0, 0.0
    series = []
    for pt in curve:
        e = pt["equity"]
        peak = e if peak is None else max(peak, e)
        dd = peak - e
        pct = dd / peak * 100 if peak else 0.0
        series.append({"at": pt["at"], "drawdown_pct": round(pct, 2)})
        if dd > max_usd:
            max_usd, max_pct = dd, pct
    cur = series[-1]["drawdown_pct"] if series else 0.0
    return {"max_usd": round(max_usd, 2), "max_pct": round(max_pct, 2), "current_pct": cur, "series": series}


def summary(closed: list[dict]) -> dict:
    n = len(closed)
    wins = [p for p in closed if p["net_pnl"] > 0]
    losses = [p for p in closed if p["net_pnl"] <= 0]
    won = sum(p["net_pnl"] for p in wins)
    lost = -sum(p["net_pnl"] for p in losses)
    rs = [p["r_multiple"] for p in closed if p.get("r_multiple") is not None]
    planned = [p["planned_rr"] for p in closed if p.get("planned_rr") is not None]
    reasons: dict[str, int] = {}
    for p in closed:
        reasons[p["exit_reason"]] = reasons.get(p["exit_reason"], 0) + 1
    return {
        "trades": n,
        "wins": len(wins),
        "losses": len(losses),
        "win_rate_pct": round(len(wins) / n * 100, 1) if n else None,
        # None when there are no losses yet: an infinite profit factor is not a useful number.
        "profit_factor": round(won / lost, 2) if lost > 0 else None,
        "net_pnl": round(sum(p["net_pnl"] for p in closed), 2),
        "gross_pnl": round(sum(p["gross_pnl"] for p in closed), 2),
        "avg_win": round(won / len(wins), 2) if wins else None,
        "avg_loss": round(-lost / len(losses), 2) if losses else None,
        "avg_planned_rr": round(sum(planned) / len(planned), 2) if planned else None,
        "avg_r_multiple": round(sum(rs) / len(rs), 2) if rs else None,
        "costs": {
            "execution": round(sum(p["execution_cost"] for p in closed), 2),
            "commission": round(sum(p["commission"] for p in closed), 2),
            "swap": round(sum(p["swap"] for p in closed), 2),
        },
        "exit_reasons": reasons,
    }
