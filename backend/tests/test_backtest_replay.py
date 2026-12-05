"""Decision replay (pure). The decisions and prices are invented to exercise each rule."""

from datetime import UTC, datetime, timedelta

from app.backtest import engine as bt
from app.backtest import replay
from app.consensus import decision
from app.paper import engine as pe
from tests.test_consensus import CFG, CTX, RISK, ROLES, judged, team

T0 = datetime(2026, 12, 1, 14, 0, tzinfo=UTC)
C = pe.Costs(0.4, 0.1, 0.0, 0.4, 0.1, 2.0, 0.1)
RISK_ATR = RISK | {"atr_h4": 20.0}  # stop distance 30 = 1.5 x ATR 20


def inputs(rr_long=2.0):
    risk = RISK_ATR | {"long": RISK["long"] | {"rr": rr_long, "target": 3700 + 30 * rr_long}}
    return {
        "ballots": team(dict.fromkeys(ROLES, "bullish"), conf=80),
        "config": CFG,
        "judge": judged("BULLISH", 75),
        "risk": risk,
        "context": CTX,
    }


def stored(i, inp, at):
    out = decision.compute(inp)
    return {
        "id": f"d{i}",
        "created_at": at,
        "decision": out["decision"],
        "approved": out["approved"],
        "trade_plan": out["trade_plan"],
        "inputs": inp,
    }


def params(**kw):
    base = {
        "signal": "h4_structure",
        "start": T0,
        "end": T0 + timedelta(days=5),
        "starting_balance": 10_000.0,
        "risk_per_trade_pct": 1.0,
        "stop_atr_multiple": 1.5,
        "min_rr": 1.5,
        "event_blackout_hours": 2.0,
        "extreme_vol_percentile": 95,
        "max_hold_hours": 72,
        "max_leverage": 10,
        "min_qty": 0.01,
        "order_ttl_minutes": 30,
        "costs": C,
    }
    return bt.Params(**(base | kw))


def h1_rising(n=48):
    return [pe.Bar(T0 + timedelta(hours=i), 3700 + i, 3701.5 + i, 3699 + i, 3701 + i) for i in range(n)]


def test_no_override_reproduces_every_stored_decision():
    ds = [stored(0, inputs(2.0), T0), stored(1, inputs(1.2), T0 + timedelta(hours=4))]
    out = replay.run(ds, {}, h1_rising(), params(), params())
    assert out["changed"] == 0 and out["could_not_replay"] == 0
    assert [r["replayed"] for r in out["decisions"]] == [d["decision"] for d in ds]
    assert out["original"]["summary"] == out["replayed"]["summary"]


def test_lower_minimum_reward_risk_approves_a_vetoed_decision():
    d = stored(0, inputs(1.2), T0)
    assert d["decision"] == "NO_TRADE" and not d["approved"]
    out = replay.run([d], {"risk_min_rr": 1.1}, h1_rising(), params(min_rr=1.1), params())
    row = out["decisions"][0]
    assert row["changed"] and row["replayed"] == "STRONG_BUY"
    assert out["original"]["summary"]["trades"] == 0
    assert out["replayed"]["summary"]["trades"] + (1 if out["replayed"]["open_at_end"] else 0) == 1


def test_stop_multiple_recomputes_stops_and_reward_risk_but_keeps_targets():
    x = replay.replay_inputs(inputs(2.0), {"risk_stop_atr_multiple": 3.0})
    assert x["risk"]["stop_distance"] == 60.0
    assert x["risk"]["long"]["stop"] == 3640.0 and x["risk"]["long"]["target"] == 3760.0
    assert x["risk"]["long"]["rr"] == 1.0
    assert inputs(2.0)["risk"]["long"]["stop"] == 3670.0  # the stored inputs are not modified


def test_data_quality_override_reevaluates_the_gate():
    inp = inputs() | {"context": CTX | {"data_quality": "warning", "quality_ok": False}}
    assert decision.compute(inp)["decision"] == "NO_TRADE"
    x = replay.replay_inputs(inp, {"risk_min_data_quality": "warning"})
    assert x["context"]["quality_ok"] is True
    assert decision.compute(x)["decision"] == "STRONG_BUY"


def test_unreplayable_inputs_are_reported_not_hidden():
    out = replay.run(
        [
            {
                "id": "old",
                "created_at": T0,
                "decision": "BUY",
                "approved": False,
                "trade_plan": None,
                "inputs": {},
            }
        ],
        {},
        h1_rising(),
        params(),
        params(),
    )
    assert out["could_not_replay"] == 1 and "error" in out["decisions"][0]
