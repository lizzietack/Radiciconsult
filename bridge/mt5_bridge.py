"""MT5 price bridge: serves READ-ONLY prices from a running MetaTrader 5 terminal to the HQ.

Runs on the Windows PC where MT5 is installed and logged in (the MetaTrader5 Python package only works
there). The HQ's containers call it at http://host.docker.internal:<port>.

What it can do: list symbols, return closed and forming bars (M5, M15, M30, H1) and the latest bid/ask.
What it cannot do: it never calls order_send, order_check, positions_*, orders_* or any other trading
function (a test in the HQ checks this file for them). Your MT5 login and password stay in MT5: the bridge
attaches to the terminal that is already running and never sees them.

Times: MT5 reports bar times in the broker's server clock, not UTC. The bridge works out the offset from a
fresh tick and converts every time to UTC. Most brokers keep their clock at New York + 7 hours (so the day
ends at the New York close); when that matches, the bridge applies it per bar, which handles daylight
saving changes in the history. The offset in use is shown at /health.

Start it with scripts\\mt5-bridge.ps1 (it creates the venv, installs MetaTrader5 and sets the token).
"""

import hmac
import json
import os
import sys
import time
from datetime import UTC, datetime, timedelta
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse
from zoneinfo import ZoneInfo

import MetaTrader5 as mt5  # noqa: N813  (Windows only: pip install MetaTrader5)

ROOT = Path(__file__).resolve().parent.parent
STATE = Path(__file__).resolve().parent / "mt5_bridge_state.json"
NY = ZoneInfo("America/New_York")
TIMEFRAMES = {
    "M5": mt5.TIMEFRAME_M5,
    "M15": mt5.TIMEFRAME_M15,
    "M30": mt5.TIMEFRAME_M30,
    "H1": mt5.TIMEFRAME_H1,
}
MAX_COUNT = 50_000
PROBES = ("EURUSD", "GBPUSD", "USDJPY", "XAUUSD")  # liquid symbols used to read the server clock


def read_env(path: Path) -> dict[str, str]:
    out: dict[str, str] = {}
    if path.exists():
        for line in path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, _, v = line.partition("=")
                out[k.strip()] = v.strip()
    return out


ENV = read_env(ROOT / ".env")
TOKEN = os.environ.get("MT5_BRIDGE_TOKEN") or ENV.get("MT5_BRIDGE_TOKEN", "")
HOST = os.environ.get("MT5_BRIDGE_HOST") or ENV.get("MT5_BRIDGE_HOST") or "127.0.0.1"
PORT = int(os.environ.get("MT5_BRIDGE_PORT") or ENV.get("MT5_BRIDGE_PORT") or 8765)
FIXED_OFFSET = os.environ.get("MT5_SERVER_UTC_OFFSET_HOURS") or ENV.get("MT5_SERVER_UTC_OFFSET_HOURS", "")


# --- server clock ------------------------------------------------------------------------------------


def ny_plus7(utc: datetime) -> int:
    """Seconds the 'New York + 7 h' clock is ahead of UTC at that moment (+2 h in winter, +3 h in summer)."""
    return int(utc.astimezone(NY).utcoffset().total_seconds()) + 7 * 3600


def fx_open(utc: datetime) -> bool:
    """Forex trades from Sunday 17:00 to Friday 17:00 New York time."""
    ny = utc.astimezone(NY)
    if ny.weekday() == 5:
        return False
    if ny.weekday() == 4 and ny.hour >= 17:
        return False
    return not (ny.weekday() == 6 and ny.hour < 17)


class Clock:
    """Converts MT5 server times to UTC."""

    def __init__(self):
        self.mode = "unknown"  # ny_close | fixed | unknown
        self.offset = 0  # seconds, for "fixed"
        self.detected_at: str | None = None
        self.how = ""
        self.last_try = 0.0
        if FIXED_OFFSET:
            self.mode, self.offset, self.how = "fixed", int(float(FIXED_OFFSET) * 3600), "set in .env"
        elif STATE.exists():
            try:
                s = json.loads(STATE.read_text())
                self.mode, self.offset = s["mode"], int(s["offset"])
                self.detected_at, self.how = s.get("detected_at"), "remembered from the last detection"
            except (ValueError, KeyError):
                pass

    def maybe_detect(self) -> None:
        """Re-check the clock at most every 10 minutes (daylight saving changes it twice a year)."""
        if time.time() - self.last_try > 600 or self.mode == "unknown":
            self.detect()

    def detect(self) -> None:
        if FIXED_OFFSET:
            return
        now = time.time()
        self.last_try = now
        best = None
        for sym in PROBES:
            mt5.symbol_select(sym, True)
            t = mt5.symbol_info_tick(sym)
            if t and t.time:
                best = t.time if best is None else max(best, t.time)
        if best is None or not fx_open(datetime.fromtimestamp(now, UTC)):
            return  # at the weekend every tick is old, so the clock cannot be read
        raw = best - now  # server clock minus UTC, plus however old the tick is
        hours = round(raw / 1800) / 2  # nearest half hour
        if abs(raw - hours * 3600) > 20 * 60:
            return  # the newest tick is too old (market closed): keep what we had
        off = int(hours * 3600)
        if not -12 * 3600 <= off <= 14 * 3600:
            return  # not a real time zone: the tick was old
        if off == ny_plus7(datetime.fromtimestamp(now, UTC)):
            self.mode, self.offset = "ny_close", off
        else:
            self.mode, self.offset = "fixed", off
        self.detected_at, self.how = datetime.now(UTC).isoformat(), "detected from a fresh tick"
        STATE.write_text(json.dumps({"mode": self.mode, "offset": self.offset, "detected_at": self.detected_at}))

    def to_utc(self, server_ts: int) -> int:
        if self.mode == "ny_close":
            guess = datetime.fromtimestamp(server_ts - 2 * 3600, UTC)
            off = ny_plus7(guess)
            if ny_plus7(datetime.fromtimestamp(server_ts - off, UTC)) != off:
                off = ny_plus7(datetime.fromtimestamp(server_ts - off, UTC))
            return server_ts - off
        return server_ts - self.offset

    def describe(self) -> dict:
        return {
            "mode": self.mode,
            "offset_hours": self.offset / 3600,
            "detected_at": self.detected_at,
            "how": self.how,
        }


CLOCK = Clock()


# --- MT5 access (read-only) ------------------------------------------------------------------------------


def ensure_terminal() -> str | None:
    if mt5.terminal_info() is not None:
        return None
    if not mt5.initialize():
        return f"cannot attach to the MetaTrader 5 terminal: {mt5.last_error()}"
    return None


def health() -> dict:
    err = ensure_terminal()
    if err:
        return {"ok": False, "error": err}
    CLOCK.maybe_detect()
    acc = mt5.account_info()
    term = mt5.terminal_info()
    demo = acc is not None and acc.trade_mode == mt5.ACCOUNT_TRADE_MODE_DEMO
    return {
        "ok": CLOCK.mode != "unknown",
        "error": None
        if CLOCK.mode != "unknown"
        else "server clock not known yet: it is read from a fresh tick while the market is open",
        "connected": bool(term and term.connected),
        "server": acc.server if acc else None,
        "account_type": "demo" if demo else ("real" if acc else None),
        "company": acc.company if acc else None,
        "clock": CLOCK.describe(),
        "bridge_utc": datetime.now(UTC).isoformat(),
    }


def symbols() -> dict:
    err = ensure_terminal()
    if err:
        raise RuntimeError(err)
    return {"symbols": sorted(s.name for s in (mt5.symbols_get() or []))}


def rates(symbol: str, timeframe: str, count: int) -> dict:
    err = ensure_terminal()
    if err:
        raise RuntimeError(err)
    if timeframe not in TIMEFRAMES:
        raise ValueError(f"timeframe must be one of {', '.join(TIMEFRAMES)}")
    CLOCK.maybe_detect()
    if CLOCK.mode == "unknown":
        raise RuntimeError("server clock not known yet (needs a fresh tick while the market is open)")
    if not mt5.symbol_select(symbol, True):
        raise ValueError(f"unknown symbol {symbol!r}")
    data = mt5.copy_rates_from_pos(symbol, TIMEFRAMES[timeframe], 0, max(1, min(count, MAX_COUNT)))
    if data is None:
        raise RuntimeError(f"no bars returned: {mt5.last_error()}")
    bars = [
        {
            "t": CLOCK.to_utc(int(r["time"])),
            "o": float(r["open"]),
            "h": float(r["high"]),
            "l": float(r["low"]),
            "c": float(r["close"]),
            "v": int(r["tick_volume"]),
        }
        for r in data
    ]
    # Bars are oldest first; the HQ decides which are complete from their start time and length.
    return {"symbol": symbol, "timeframe": timeframe, "bars": bars, "clock": CLOCK.describe()}


def tick(symbol: str) -> dict:
    err = ensure_terminal()
    if err:
        raise RuntimeError(err)
    if not mt5.symbol_select(symbol, True):
        raise ValueError(f"unknown symbol {symbol!r}")
    t = mt5.symbol_info_tick(symbol)
    if t is None or not t.time:
        raise RuntimeError(f"no price for {symbol}")
    CLOCK.maybe_detect()
    return {
        "symbol": symbol,
        "t": CLOCK.to_utc(int(t.time)) if CLOCK.mode != "unknown" else None,
        "bid": float(t.bid),
        "ask": float(t.ask),
    }


# --- HTTP -----------------------------------------------------------------------------------------------


class Handler(BaseHTTPRequestHandler):
    server_version = "HQ-MT5-Bridge/1"

    def _send(self, code: int, body: dict) -> None:
        raw = json.dumps(body).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def do_GET(self) -> None:  # noqa: N802
        given = self.headers.get("X-Bridge-Token", "").encode("utf-8", "replace")
        if not hmac.compare_digest(given, TOKEN.encode()):
            return self._send(401, {"error": "missing or wrong X-Bridge-Token"})
        url = urlparse(self.path)
        q = {k: v[0] for k, v in parse_qs(url.query).items()}
        try:
            if url.path == "/health":
                return self._send(200, health())
            if url.path == "/symbols":
                return self._send(200, symbols())
            if url.path == "/rates":
                return self._send(200, rates(q.get("symbol", ""), q.get("timeframe", ""), int(q.get("count", "500"))))
            if url.path == "/tick":
                return self._send(200, tick(q.get("symbol", "")))
            return self._send(404, {"error": "unknown path"})
        except ValueError as e:
            return self._send(400, {"error": str(e)})
        except RuntimeError as e:
            return self._send(503, {"error": str(e)})

    def do_POST(self) -> None:  # noqa: N802
        self._send(405, {"error": "read-only"})

    do_PUT = do_DELETE = do_PATCH = do_POST  # noqa: N815

    def log_message(self, fmt: str, *args) -> None:
        sys.stderr.write("%s %s\n" % (datetime.now().strftime("%H:%M:%S"), fmt % args))


def main() -> None:
    if len(TOKEN) < 24:
        sys.exit("MT5_BRIDGE_TOKEN is missing or too short in .env. Start the bridge with scripts\\mt5-bridge.ps1.")
    err = ensure_terminal()
    if err:
        sys.exit(err + "\nOpen MetaTrader 5, log in to your demo account, then start the bridge again.")
    CLOCK.detect()
    info = health()
    print(f"MT5 bridge on http://{HOST}:{PORT}  (read-only)")
    print(f"  account: {info.get('company')} {info.get('server')} ({info.get('account_type')})")
    print(f"  server clock: {CLOCK.describe()}")
    print("  Leave this window open while the HQ should receive MT5 prices. Ctrl+C stops it.")
    try:
        server = HTTPServer((HOST, PORT), Handler)
    except OSError as e:
        sys.exit(
            f"Cannot listen on {HOST}:{PORT} ({e}).\n"
            "Windows may reserve this port (Hyper-V, WSL and Docker reserve ranges), or another program uses it.\n"
            "See the reserved ranges with:  netsh interface ipv4 show excludedportrange protocol=tcp\n"
            "Then pick a free port outside them and set BOTH lines in .env, for example:\n"
            "  MT5_BRIDGE_PORT=18765\n"
            "  MT5_BRIDGE_URL=http://host.docker.internal:18765\n"
            "and restart the bridge and the HQ (docker compose up -d)."
        )
    server.serve_forever()


if __name__ == "__main__":
    main()
