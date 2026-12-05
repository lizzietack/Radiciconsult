"""The MT5 bridge against a fake MetaTrader5 module (the real one only runs on Windows with MT5 open).
Run from the repository root:  python3 -m pytest -q bridge/tests"""

import ast
import importlib
import json
import sys
import threading
import types
import urllib.request
from datetime import UTC, datetime
from http.server import HTTPServer
from pathlib import Path

import pytest

BRIDGE = Path(__file__).resolve().parent.parent / "mt5_bridge.py"
TOKEN = "t" * 32


def fake_mt5(server_offset_s: int, now: float):
    m = types.SimpleNamespace()
    m.TIMEFRAME_M5, m.TIMEFRAME_M15, m.TIMEFRAME_M30, m.TIMEFRAME_H1 = 5, 15, 30, 16385
    m.ACCOUNT_TRADE_MODE_DEMO = 0
    m.initialize = lambda: True
    m.terminal_info = lambda: types.SimpleNamespace(connected=True)
    m.account_info = lambda: types.SimpleNamespace(trade_mode=0, server="Broker-Demo", company="Broker Ltd")
    m.last_error = lambda: (1, "ok")
    m.symbols_get = lambda: [types.SimpleNamespace(name=n) for n in ("EURUSD.pro", "GBPUSD.pro", "XAUUSD")]
    m.symbol_select = lambda s, on: s in ("EURUSD.pro", "GBPUSD.pro", "XAUUSD", "EURUSD", "GBPUSD", "USDJPY")
    m.symbol_info_tick = lambda s: types.SimpleNamespace(time=int(now) + server_offset_s - 3, bid=1.1, ask=1.1002)

    def rates(sym, tf, start, count):
        step = {5: 300, 15: 900, 30: 1800, 16385: 3600}[tf]
        last = (int(now) // step) * step + server_offset_s
        return [
            {"time": last - step * i, "open": 1.1, "high": 1.2, "low": 1.0, "close": 1.15, "tick_volume": 7}
            for i in reversed(range(count))
        ]

    m.copy_rates_from_pos = rates
    return m


def load(monkeypatch, tmp_path, offset_s, now):
    monkeypatch.setitem(sys.modules, "MetaTrader5", fake_mt5(offset_s, now))
    monkeypatch.setenv("MT5_BRIDGE_TOKEN", TOKEN)
    monkeypatch.delenv("MT5_SERVER_UTC_OFFSET_HOURS", raising=False)
    spec = importlib.util.spec_from_file_location("mt5_bridge_under_test", BRIDGE)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    mod.STATE = tmp_path / "state.json"
    mod.CLOCK = mod.Clock()
    monkeypatch.setattr(mod.time, "time", lambda: now)
    return mod


def test_no_trading_functions_are_called():
    tree = ast.parse(BRIDGE.read_text())
    called = {n.func.attr for n in ast.walk(tree) if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)
              and isinstance(n.func.value, ast.Name) and n.func.value.id == "mt5"}
    allowed = {"initialize", "terminal_info", "account_info", "last_error", "symbols_get", "symbol_select",
               "symbol_info_tick", "copy_rates_from_pos"}
    assert called <= allowed, called - allowed
    assert "mt5.order" not in BRIDGE.read_text() and "mt5.position" not in BRIDGE.read_text()


def test_winter_new_york_close_clock(monkeypatch, tmp_path):
    now = datetime(2026, 12, 2, 10, 0, 20, tzinfo=UTC).timestamp()  # Wednesday, NY on EST: server = UTC+2
    b = load(monkeypatch, tmp_path, 2 * 3600, now)
    h = b.health()
    assert h["ok"] and h["clock"]["mode"] == "ny_close" and h["clock"]["offset_hours"] == 2
    assert h["account_type"] == "demo"
    r = b.rates("EURUSD.pro", "H1", 3)
    assert [x["t"] for x in r["bars"]][-1] == int(datetime(2026, 12, 2, 10, tzinfo=UTC).timestamp())
    assert json.loads((tmp_path / "state.json").read_text())["mode"] == "ny_close"


def test_history_across_daylight_saving_is_converted_per_bar(monkeypatch, tmp_path):
    now = datetime(2026, 12, 2, 10, 0, 20, tzinfo=UTC).timestamp()
    b = load(monkeypatch, tmp_path, 2 * 3600, now)
    b.health()
    # A July bar at server 12:00 is 09:00 UTC (summer: UTC+3); a December one at 12:00 is 10:00 UTC.
    july = int(datetime(2026, 7, 15, 12, tzinfo=UTC).timestamp())
    dec = int(datetime(2026, 12, 1, 12, tzinfo=UTC).timestamp())
    assert datetime.fromtimestamp(b.CLOCK.to_utc(july), UTC).hour == 9
    assert datetime.fromtimestamp(b.CLOCK.to_utc(dec), UTC).hour == 10


def test_fixed_offset_broker(monkeypatch, tmp_path):
    now = datetime(2026, 12, 2, 10, 0, 20, tzinfo=UTC).timestamp()
    b = load(monkeypatch, tmp_path, 0, now)  # a broker on UTC
    assert b.health()["clock"] == b.health()["clock"] | {"mode": "fixed", "offset_hours": 0}


def test_stale_tick_keeps_the_clock_unknown(monkeypatch, tmp_path):
    now = datetime(2026, 12, 5, 12, tzinfo=UTC).timestamp()  # Saturday
    b = load(monkeypatch, tmp_path, 2 * 3600, now)
    b.mt5.symbol_info_tick = lambda s: types.SimpleNamespace(time=int(now) + 2 * 3600 - 86400, bid=1, ask=1)
    h = b.health()
    assert not h["ok"] and "fresh tick" in h["error"]
    with pytest.raises(RuntimeError, match="server clock"):
        b.rates("EURUSD.pro", "H1", 3)


def test_http_requires_the_token_and_is_read_only(monkeypatch, tmp_path):
    now = datetime(2026, 12, 2, 10, 0, 20, tzinfo=UTC).timestamp()
    b = load(monkeypatch, tmp_path, 2 * 3600, now)
    srv = HTTPServer(("127.0.0.1", 0), b.Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{srv.server_port}"

    def get(path, token=TOKEN, method="GET"):
        req = urllib.request.Request(base + path, method=method, headers={"X-Bridge-Token": token})
        try:
            with urllib.request.urlopen(req) as r:
                return r.status, json.loads(r.read())
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read())

    try:
        assert get("/health", token="wrong")[0] == 401
        assert get("/health", token="w\u00e9rong")[0] == 401  # non-ASCII must be refused, not crash
        assert get("/rates?symbol=EURUSD.pro&timeframe=M5&count=x")[0] == 400
        assert get("/symbols")[1]["symbols"] == ["EURUSD.pro", "GBPUSD.pro", "XAUUSD"]
        code, body = get("/rates?symbol=EURUSD.pro&timeframe=M5&count=2")
        assert code == 200 and len(body["bars"]) == 2
        assert get("/rates?symbol=EURUSD.pro&timeframe=H4&count=2")[0] == 400
        assert get("/rates?symbol=NOPE&timeframe=H1&count=2")[0] == 400
        assert get("/tick?symbol=EURUSD.pro")[1]["bid"] == 1.1
        assert get("/tick?symbol=EURUSD.pro", method="POST")[0] == 405
    finally:
        srv.shutdown()
