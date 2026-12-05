# Development status

Last updated: 2026-12-05 (UTC)

| Phase | Status |
|---|---|
| 1 Foundation | **Done.** Tested in a Linux Docker sandbox |
| 2 Market intelligence | **Done.** Verified with real data on the user's PC (Twelve Data, FRED, Finnhub news). The Finnhub calendar is not in the user's plan; FRED release dates are used instead. |
| 3 AI analyst team | **Done, with one deviation.** All nine roles returned valid reports from a real model on the user's PC (2026-12-03), but the model is **OpenAI `gpt-5-mini` (cloud)**, not a local one: the user's PC has no GPU and local models were too slow (see "Phase 3" below). |
| 4 Debate & consensus | **3 of 4 criteria met on real data (2026-12-04).** Disagreement, debate and reproducibility verified; the risk veto awaits a BUY/SELL proposal. Three defects found in real runs, all fixed. See "Phase 4" below. |
| 5 Gold dashboard | **Built; checked in the sandbox** (real empty stack, plus mocked data for the UI). Waiting for a look on the user's PC with real data. See "Phase 5" below. |
| 6 Paper trading | **Built; running on the user's PC** (real account and prices, 2026-12-04). No paper trade yet: no decision has been approved since. Simulator tested in the sandbox with simulated prices. See "Phase 6" below. |
| 7 Intelligence improvement | **Prediction accountability and backtesting built (2026-12-04/05)**, tested in the sandbox with simulated prices. Backtesting has not yet been run on real stored history (the sandbox has no price key). See "Phase 7" and "Backtesting" below. |
| Alerts (spec §12) | **Built (2026-12-04); checked in the sandbox** (rules with simulated data, the page with mocked data, the scan running on the real empty stack). See "Alerts" below. |
| Other markets (forex, crypto) | **Built (2026-12-05).** The MT5 bridge runs on the user's PC and the HQ reaches it (Exness demo). A real BTCUSD price from Binance shows on the dashboard. No real forex bars yet (forex closed). See "Other markets" below. |
| Telegram alerts | **Connected (2026-12-05).** A real test message from the user's own bot arrived on the user's phone. A real alert has not yet been seen arriving by Telegram. See "Telegram alerts" below. |
| Settings page | **Built (2026-12-04); checked in the sandbox** (real stack and mocked data). 28 risk, consensus, paper and cost settings can be changed from the dashboard within fixed bounds, with a change history. See "Settings" below. |
| Dashboard redesign | **Done (2026-12-04); checked in the sandbox** at 375, 768, 1024 and 1440 px, with the full browser test suite passing. Look only: no data or behaviour changed. See "Dashboard redesign" below and `docs/DESIGN.md`. |
| 8 Hardening | **Built (2026-12-05); checked in the sandbox.** Write rate limits, secret scan, audits, stall alerts, quote retention, memory ceilings, CI workflow, runbook. The first CI run on GitHub passed every step. See "Phase 8" below. |

**Platforms:** macOS, Windows (Docker Desktop with WSL 2) and Linux. Windows support was verified as described in Phase 2 below. It has **not** been run on a real Windows or macOS machine.

**Acceptance criteria (spec §18), current state:**

| Criterion | State |
|---|---|
| Starts through Docker Compose | Met on Linux (sandbox) and **Windows** (user's PC, Docker Desktop). Not yet run on macOS. |
| Connects to Ollama | **Met** on the user's Windows PC: real inference ran (`mistral-nemo` produced valid reports for 3 roles). It runs on CPU only there, at roughly 1.5 tokens/s, so Ollama is now the fallback rather than the main analyst model. |
| Connects to at least one real XAUUSD provider | **Met** (2026-12-03, user's Windows PC): Twelve Data live tests pass for all 7 timeframes and the quote, with every series passing validation and fresh. |
| Retrieves verifiable financial news | **Met** (2026-12-03): the Finnhub live test passes (every item has a source URL and timestamp), and news is syncing on the dashboard. |
| No real-money execution possible | Met: no execution code exists. Tests block order, trade and position endpoints in the OANDA adapter, and any write method in the Twelve Data adapter. |
| Final judgement by Claude | **Working** (2026-12-03): first real verdict on XAUUSD, NO_TRADE at 45% confidence, with reasoning that cites the real price action, FRED real yields and a news headline. |
| All nine analyst roles produce structured outputs | **Met** (2026-12-03, user's PC): 9 of 9 valid on the first attempt from OpenAI `gpt-5-mini`, 16-33 s each, about $0.03 per run. With a local model on that PC's CPU, only 3 of 9 finished within the 10-minute limit. |
| Missing data and failed AI services are handled safely | Partly: tested with simulated failures for the analyst team (model down, invalid output, time budget, rejected data) and the Phase 4 workflow (model and Claude unreachable mid-run, stale data, critical news). |
| Agents can independently disagree | **Met (real data, 2026-12-04).** The specialists cannot see each other's reports before the debate (tested). In the real run 3 were bullish and 4 neutral, and the Strategist named 3 disagreements. |
| The debate process works | **Met (real data, 2026-12-04).** The run after the fixes held a debate, every debater reassessed, and each kept-or-changed reason is consistent with its position. (Two defects in the first run, both fixed: see below.) |
| The consensus engine produces reproducible results | **Met (real data, 2026-12-04).** The real run's decision recomputed from its stored inputs: identical. |
| Risk vetoes are enforced | **Not yet met on real data.** Enforced in code and by database checks, tested against the real Postgres with simulated replies. The real run's decision was NEUTRAL / WAIT, so there was no proposal to veto. |
| Predictions are recorded and evaluated | **Not yet met on real data.** Every judgement now has a horizon and is checked against the stored price when it ends; tested with simulated prices. Waiting for the first real horizons to end on the user's PC. |
| Paper trades are simulated using realistic execution assumptions | **Not yet met on real data.** The simulator (spread, slippage, delay, stop gaps, financing) is built and tested with simulated prices. No approved decision has been traded on real prices yet. |
| All other criteria | Phase 5 and later |

---

## Phase 8: Hardening (built 2026-12-05, at the user's request)

### Implemented
- **Security**
  - The dashboard proxy limits writes: 10 a minute per path, 60 in all (HTTP 429 after that).
  - The MT5 bridge compares its token as bytes, so an odd header is refused instead of crashing the
    request handler.
  - `scripts/check_secrets.py` scans tracked files for key and token formats, filled-in secret lines in
    env files, and a tracked `.env`.
  - Dependency audits: `pip-audit` (backend lock file) and `npm audit` (frontend), 0 known
    vulnerabilities on 2026-12-05.
- **Reliability**
  - New alert rule "Stalled price feeds and workers" (warning, on by default, so it reaches Telegram):
    prices for a switched-on market stop while its market is open, or a worker stops sending heartbeats.
  - Workers now keep a "last seen" time without expiry so a stall's start is known.
  - The gold and other-market alert scans take a Redis lock, so they never overwrite each other's state.
- **Resources**
  - Migration 0015: quotes compressed after 14 days and dropped after 180 days.
  - Bars are not compressed, because loading history still inserts older bars.
  - Memory ceilings on every service (384 MB to 2 GB; idle use measured at 8 to 250 MB).
- **Testing**
  - GitHub Actions workflow `.github/workflows/ci.yml`: secret scan, bridge tests, the full stack with
    Docker Compose, backend lint and tests, frontend type check and audit, browser tests.
- **Documentation**
  - `docs/RUNBOOK.md`: daily use, what each stall alert means, fixes for common failures, upgrades,
    retention.
  - OPERATIONS security notes updated: the proxy now accepts some writes.

### Tested (sandbox)
- Stall rule against real Postgres with simulated quotes and heartbeats:
  - an open market with old prices alerts once per stall;
  - a closed or just-reopened market does not;
  - a silent worker alerts, and a busy agents worker does not.
- The alert-scan lock: a second holder is refused, and the lock is released after use.
- Quote compression and retention policies created. A row was inserted into a compressed chunk and read
  back (checked by hand).
- The rate limit: a browser test sees 429 after 10 writes to one path.
- Full suites: backend 382 passed, browser 39 passed, bridge 6 passed. Secret scan clean.

### Not yet verified: please read
- CI: the first run on GitHub (commit cbdc444, run 47530190453) passed every step: secret scan, bridge
  tests, stack build, lint, backend tests, type check and audit, browser tests.
- The memory ceilings are estimates from idle use. A long analysis or a large backtest on the user's PC
  could be closer to them; a service that hits its ceiling restarts and is visible in `docker compose ps`.
- If the paper worker itself stops, no stall alert is raised (the alert scan runs on it); the container
  health check shows it.
- Phase 8 did not include a third-party penetration test or load test.

---

## Other markets: forex via MT5, crypto via Binance (built 2026-12-05, at the user's request)

The user asked for agent verdicts on forex and crypto as well as gold, with markets switched on from
the dashboard. The OANDA API is not available in the user's region, so forex comes from the user's
MetaTrader 5 demo account through a bridge on their PC.

### Implemented
- **MT5 bridge** (`bridge/mt5_bridge.py`, started with `scripts/mt5-bridge.ps1`): a small Windows HTTP
  server using the `MetaTrader5` package. Read-only: health, symbols, bars (M5, M15, M30, H1) and the
  latest bid/ask. Needs a shared token; refuses every method but GET; contains no trading calls.
  Converts the broker's clock to UTC (detected from a fresh tick; New York close with daylight saving,
  or a fixed offset).
- **Binance** public market data for BTC, ETH, SOL and XRP (USDT prices, no key).
- Price source per market: gold keeps `MARKET_DATA_PROVIDER`; forex reads MT5; crypto reads Binance.
  4-hour, daily and weekly forex bars are built from hourly bars on UTC boundaries.
- **Market registry**: gold always on; 7 forex majors and 4 crypto can be switched on (Live Markets
  page). Switched-on markets sync every 1 min (quotes) and 5 min (bars).
- **Full pipeline per market**: the analysts, debate, Claude, consensus and risk rules run for the chosen
  market, with mandates and news ordering suited to forex or crypto. Runs for markets other than gold
  are **on demand only** (Run analysis), one run at a time.
- **Paper trading per market**: one shared USD account; at most one position per market; sizes in
  units (forex) or coins (crypto); P&L converted to USD (USD/JPY etc. at the exit price); fixed cost
  assumptions per market (forex: 1 pip spread, 0.2 pip slippage, 0.5 pip a night financing; crypto: a
  stated spread, no financing, rollover at 00:00 UTC). Migration 0014 widens the price columns.
- Prediction checks and alerts (price moves, structure, consensus changes, disagreement,
  invalidation) run for each switched-on market; alert titles name the market.
- Dashboard: market switches, latest decision, Run analysis, Refresh and an MT5 bridge check on Live
  Markets; a Market selector on the Analysts, Debate, Consensus and Paper pages.

### Tested (sandbox, with fakes only)
- Bridge: 6 tests with a fake MetaTrader5 module (no trading calls in the file, clock detection
  winter/summer and per-bar daylight saving, a weekend's stale tick is not used, token and read-only HTTP).
- MT5 and Binance adapters against recorded-style fake responses (H1 to H4/D1/W1 aggregation, symbol
  mapping, errors).
- Registry, Markets API and a USD/JPY paper trade (sizing in units, P&L in USD) against the real
  Postgres with simulated MT5 prices. Unit tests for the paper maths of USD-quoted pairs and crypto.
- Browser tests: the Markets page on the real (empty) stack, and switching a market on, running its
  analysis and choosing it on the Consensus page with mocked responses.
- Full backend suite 377 passed, browser suite 39 passed.

### First start on the user's PC (2026-12-05)
- The setup script created the venv and installed `MetaTrader5` on Python 3.14, then the bridge stopped:
  Windows Python has no time-zone database, so "America/New_York" was not found. Fixed: the script now
  installs `tzdata` (also into an existing venv). Not yet re-run.
- Second start: MT5 attached to the Exness demo account (Exness-MT5Trial10), clock unknown (Saturday,
  as expected), then the HTTP server could not open port 8765 (WinError 10013: the port is reserved by
  Windows or in use). The bridge now explains this and how to choose another port. Port 8765 was not in Windows' reserved ranges
  (so most likely in use by another program); with `MT5_BRIDGE_PORT=18765` the bridge started and is
  running (2026-12-05).
- **The HQ reaches the bridge** (2026-12-05, Saturday): Check bridge shows the terminal connected, the
  Exness demo account, and the server clock "not known yet" (expected: forex closed). Not yet confirmed:
  clock detection when forex reopens, and real bars and quotes reaching the HQ.

### Not yet verified: please read
- **The bridge has never run against a real MetaTrader 5 terminal**, and the MT5 adapter has never read
  real bridge output. The clock detection in particular needs checking on the user's PC (Check bridge
  shows what it found).
- **Binance reached from the user's PC** (2026-12-05): BTCUSD switched on and its price shows on Live
  Markets. Not yet confirmed: complete bar history (H1 freshness) and an analysis run on BTCUSD.
- The agents' quality on forex and crypto is unknown: their prompts were written for gold and were
  only generalised. FRED macro data is US-centred.
- Paper costs for these markets are assumptions, not the user's broker's figures.
- No decision, paper trade or alert for a market other than gold has happened on real data yet.

---

## Telegram alerts (built 2026-12-05, at the user's request)

### Implemented
- **Your own bot:** the token comes only from `TELEGRAM_BOT_TOKEN` in `.env`. It is never stored in the
  database, never returned by the API or shown on the dashboard, and removed from every error message and log
  line (httpx logs request URLs, and a Bot API URL contains the token).
- **Alerts page, Telegram panel:** "Find my chat" asks Telegram which chats messaged the bot recently, and you
  pick one (or type a chat id); a switch to turn sending on or off; which alerts to send (lowest severity,
  default warning and critical; which rules, default all); "Send test message" (once per 30 s); and the last
  24 hours of sends, the last send and the last problem.
- **Delivery record:** each alert sent to Telegram gets a row in `alert_deliveries` (migration 0013): status,
  attempts, Telegram's error, message id. Temporary failures retry with a growing wait (1, 2, 4, 8 min, or
  Telegram's own "retry after"), at most 5 attempts; refusals that will not get better (bad token, unknown
  chat, bot blocked) stop at once; anything still unsent after 6 hours is dropped as no longer timely.
  Switching Telegram off drops what is waiting, so nothing arrives later by surprise. A sent or dropped row
  cannot be changed, and no row can be deleted (database trigger).
- Only alerts raised **after** Telegram is switched on are sent. At most 20 messages per minute, one a second.
- **Message:** severity, rule, title, details, the time in Accra, a link to the dashboard page
  (`DASHBOARD_PUBLIC_URL`) and the news source when there is one, and "Research and paper trading only. Not
  financial advice."
- The alert history shows "sent to Telegram", "retrying" or "not sent" on each alert.
- The browser proxy forwards three more writes from the dashboard's own origin: the Telegram settings, the
  test message and the chat lookup.

### Tested (sandbox, against a local fake of the Bot API; nothing reached Telegram)

| Test | Result |
|---|---|
| Unit: the request sent (endpoint, chat, HTML, no link previews); the token absent from errors and logs; "retry after" kept; chat list from updates; HTML escaped; Accra time; only http(s) source links; the 4096-character limit; chat id validation | **15 passed** |
| Real Postgres: nothing sent until switched on with a chat; severity and rule filters; one row per alert, never sent twice; retry after Telegram's wait, then success; permanent refusal and 6-hour expiry give up; switching off drops what waits; finished rows cannot change or be deleted; test message and its 30 s limit | **6 passed** |
| Whole backend suite | **356 passed** (35 skipped) |
| Browser: real stack without a token (setup steps shown; writes refused cross-origin and without a token; unknown path refused) and mocked UI (find a chat, choose it, switch on, save filters, test message, a refused test) | **36 passed** (2 skipped) in the whole suite |

### Verified on the user's PC (2026-12-05)
- Bot created, token in `.env`, chat found and chosen on the Alerts page; **the test message arrived on the
  user's phone.** This confirms the token, the chat and the Bot API call end to end.

### Not yet verified: please read
- **No real alert has been seen arriving by Telegram yet**, only the test message. The alert path uses the
  same send call, plus the filters, the delivery record and the retries, which were tested against the fake
  only. Confirmed once a real alert arrives and shows "sent to Telegram" in the alert history.
- The dashboard link in messages only opens on the PC running the HQ (`http://localhost:3000`) unless you set
  `DASHBOARD_PUBLIC_URL` to an address your phone can reach.
- Email is still not built.

---

## Backtesting (Phase 7, built 2026-12-05, at the user's request)

### Implemented
- **Rules backtest** (`app/backtest/engine.py`): walks stored XAUUSD H4 bars one close at a time, seeing only
  bars that had closed. A mechanical signal gives the direction: H4 market structure or an EMA20/50 trend.
  The AI analysts and Claude are **not** replayed, because a model asked about a past date may already know
  what happened next, and re-running them costs model calls. Each signal then goes through the live code:
  - `risk_legs`: stop at a multiple of the H4 ATR, target at the nearest H4 level;
  - the consensus risk review (`decision._review`): minimum reward:risk, event blackout from stored
    calendar events, extreme volatility;
  - the paper engine (`open_check`, `market_fill`, `evaluate`, `rollovers`, `pnl`): spread, slippage, gaps,
    target trade-through, swap, one position at a time, an opposite approval closes the position.
  Both shared functions were extracted from the live code, so the backtest and the live system cannot drift
  apart.
- **Decision replay** (`app/backtest/replay.py`): recomputes each stored team decision from its saved inputs
  with other settings (thresholds, minimum votes, maximum disagreement, minimum reward:risk, blackout, stop
  multiple, Risk Officer veto, data-quality minimum), then trades the original and the changed approvals the
  same way so the two can be compared.
- **Stored results**: the `backtest_runs` table (migration 0012). A finished run cannot be changed or deleted
  (database trigger). One run at a time; a run the worker did not finish is marked failed after 20 minutes.
- **More history**: a button fetches up to 5000 H4 and H1 bars (one request each). A successful load can be
  repeated after 6 hours; a failed one at once. The default backfill (1000 bars) gives only about 6 weeks of
  H1, too little for a rules backtest, which needs 300 H4 bars before its start.
- **Backtesting page** (Trading section): run either kind with settings that apply to that run only, see
  the stored history, past runs, and results: return, trades, win rate, drawdown, gold's own move over the
  period, counts of signals, vetoes and refused fills, the equity curve and the trade list. Every result
  carries its notes and warnings (for example, when the event blackout could not be applied because no
  events are stored for part of the period).

### Differences from the live paper account (stated on every result)
- Exits are checked on H1 bars (live uses M5): a stop and a target in the same hour count as the stop.
- The entry is the open of the first H1 bar after the decision plus spread and slippage; the order delay
  of a few seconds is below hourly resolution.
- Rules backtests have no Risk Officer rating and no data-quality gate (only stored, validated bars are used).

### Tested (sandbox)
- Unit tests (14) with invented prices, including **no look-ahead**: changing prices after a date leaves
  every trade closed before it unchanged. Also covered: fills at the next bar plus costs, vetoes, event
  blackout, one position at a time, a replay with no change reproducing every stored decision, and the
  stop-multiple and data-quality overrides.
- Integration tests (7) on Postgres: a full rules run stored and then immutable, refusals of bad
  parameters, not enough history, the history-load lock and wait, stale runs.
- Through the real API and worker: a rules run on the empty sandbox fails with "no stored H1 bars"; a replay
  of the 4 stored sandbox decisions (all NO TRADE, data rejected) runs and gives the replayed reasons; the
  history load reaches Twelve Data's client and records "not configured".
- Browser tests: 3 new (real stack: proxy refuses cross-origin and invalid runs, a run from the page ends
  in a real state; mocked: rules and replay results). Full suite 33 passed, 2 skipped. Backend 335 passed.

### Not yet verified: please read
- **Not yet run on real stored history.** On your PC: press "Load more history", then run a rules backtest.
- Results are a historical simulation of mechanical rules. They are not evidence of how the AI team
  would have done, and past results do not predict future ones.
- With few stored decisions, a replay can only show which decisions would change, not a meaningful
  performance difference.

---

## Dashboard redesign (2026-12-04, at the user's request)

### Implemented
- New look based on the ui-ux-pro-max skill's guidance for data-dense dark dashboards, keeping the gold accent.
  The rules, tokens, contrast figures and deviations are in `docs/DESIGN.md`.
- Grouped sidebar with icons (Markets, AI team, Trading, System), a drawer on phones and tablets, a sticky
  header with the paper-only badge, clock and alert bell, and a "Skip to content" link.
- Fira Sans and Fira Code (self-hosted), tabular figures for numbers, colour tokens shared by the pages and
  the charts, hollow up and filled down candles, ▲/▼ next to every coloured direction.
- Overview KPI row: gold price and change, team decision, paper equity, Claude's hit rate, unread alerts.
  Each shows "—" with the reason when there is no real value.
- Every page has a title; Paper Trading, Performance Analytics, Alerts and Settings had none. All tables,
  buttons and fields use shared styles.
- New frontend packages, pinned: `@fontsource/fira-sans` 5.3.0, `@fontsource/fira-code` 5.3.0,
  `lucide-react` 1.73.0.

### Tested (sandbox)
- Every page screenshotted at 375, 768, 1024 and 1440 px against the real (empty) stack and checked for
  horizontal page scroll: none. One overflow on Settings at 375 px was found and fixed.
- Candle chart checked with mocked candles (UI only).
- Browser tests: 30 passed, 2 skipped (the same two as before the redesign). TypeScript check clean.

### Not yet verified: please read
- Not yet seen on the user's PC with real prices, so the KPI row and chart have only been seen with empty
  or mocked data.
- No automated accessibility audit (e.g. axe) was run; contrast was measured by hand for the main text colours.

---

## Settings page (built 2026-12-04, at the user's request)

### Implemented

- **Changeable from the dashboard, without a restart** (`app/core/runtime.py`): 28 settings in four groups.
  - **Risk limits:** risk per trade, stop distance, minimum reward:risk, event blackout, lowest data quality,
    whether the Risk Officer can veto.
  - **Consensus engine:** the BUY/SELL and STRONG thresholds, Claude's confidence for STRONG, maximum
    disagreement, minimum votes, critical-news relevance.
  - **Paper trading costs and limits:** spread, slippage, commission, swaps, delay, target trade-through, order
    expiry, decision age, maximum hold, leverage.
  - **Analysis and cost control:** Claude calls per day, debate on/off, rounds and token budget.
- **Each value has fixed bounds** checked on the server (plus: STRONG must be above the BUY/SELL threshold).
  Anything not on the list cannot be changed from the browser: the trading mode, keys, providers, models and
  schedules stay in `.env`. The page shows those read-only, keys only as "set" or "not set".
- **The `.env` value stays the default.** A change is stored in `app_settings`; "Reset" returns to the `.env` value.
- **Every change is recorded** in `settings_changes` (migration 0011, append-only): when, which setting, from,
  to. Past decisions are unaffected: each consensus report and paper position already stores the settings it
  was made with.
- **How a change reaches the workers:** each process applies the stored changes before every task and API
  request (at most every 5 s), so it takes effect from the next run or paper tick. If the database cannot be
  read, the last values stay.
- **Page layout:** editable groups and the change history on the left; safety, models, schedules, keys and live
  provider status on the right; a link to the alert rules.

### Tested (sandbox)

| Test | Result |
|---|---|
| Unit: bounds, types, whole numbers, choices, the STRONG-above-threshold rule; only listed settings (not trading mode, keys, provider, database) can change; a change is used where the setting is read, and removing it restores the `.env` value | **11 passed** |
| Real Postgres: change stored, applied (paper costs) and recorded; repeating it records nothing; reset restores `.env` and is recorded; a second process picks up the stored change; refused changes store nothing; stored unknown keys (e.g. `trading_mode`) are ignored; history cannot be edited or deleted | **5 passed** |
| Whole backend suite | **314 passed** (35 skipped) |
| Browser: real stack (real values; a change saved, shown as changed and in the history, then reset; trading mode → 404, out of range → 422, no origin → 403) and mocked UI (refusal shown, then saved) | **30 passed** (2 skipped) |
| Rebuilt stack: a change made through the API is picked up by a worker container; tasks keep running with the per-task sync | **Pass** |

### Not yet verified: please read

- **Nothing has been changed on your PC yet.** Until you change something, every value is the `.env` value.
- **Changes apply from the next run.** An analysis already running keeps the values it started with.
- **The time a setting was in force is in the history, not on each decision.** To see what a specific decision
  used, its stored inputs on the Consensus Centre remain the record.

---

## Alerts (spec §12, built 2026-12-04, at the user's request)

### Implemented

- **Eight rules** (`app/alerts/`), each reading stored data only, run every minute by `hq.alerts.scan` on the
  paper worker:

  | Spec item | Rule as built | Default |
  |---|---|---|
  | Major economic announcements | A scheduled release of that importance is due within the lead time (also when the time is only FRED's standard release time, which the alert says); again when its actual figure is stored | high, 30 min before |
  | Breaking geopolitical news | A headline whose keyword topics include a chosen topic, published recently | geopolitics, last 90 min, at most 5 a minute |
  | Significant XAUUSD movements | Two 5-minute closes this far apart differ by at least the threshold; never on stale prices | 0.5% within 60 min |
  | Market structure changes | The swing-based trend (up / down / range) changed after a bar closed | H4 and D1 |
  | Consensus changes | The final decision differs from the previous run's | NO TRADE ↔ NEUTRAL WAIT ignored |
  | High analyst disagreement | The run's weighted disagreement reached the threshold | 0.6 (NO TRADE gate is 0.75) |
  | Invalidated trading hypotheses | Claude's current BULLISH/BEARISH call, before its horizon ends: a 5-minute close beyond the price named in its invalidation text (else the plan's stop) | on |
  | Paper trade entry and exit | Each entry and exit, and (switchable) each refused order | on |

- **Each event raises one alert**, enforced by a unique key in the database; scanning again adds nothing. A rule
  looks back 6 hours, so switching one on does not raise a flood of old events.
- **Stored permanently:** `alerts` (migration 0010) is append-only. "Read" is one bookmark time, not an edit.
- **Settings:** each rule can be switched off and its thresholds changed on the Alerts page; values are
  checked on the server (range, type, allowed choices). Stored in `app_settings`.
- **Dashboard:** a bell in the header (unread count, the latest 8, "mark all read") and an **Alerts** page
  (history filtered by rule, links to the relevant page or news source, rule settings, delivery channels).
- **Modular delivery:** the dashboard, and Telegram since 2026-12-05 (see "Telegram alerts"). Email is listed as
  "not built". A failing channel cannot stop the others or the stored record.
- **First writes through the browser proxy:** until now it forwarded reads only. It now forwards exactly two
  writes (rule settings, mark read), only from the dashboard's own origin; every other POST/PUT is refused.

### Tested (sandbox)

| Test | Result |
|---|---|
| Unit: settings defaults, overrides and validation (range, type, whole numbers, choices, lists); unknown rule; reading a price level from invalidation text (nearest on the wrong side, ignoring percentages, years and far numbers) | **15 passed** |
| Real Postgres, simulated data: each of the 8 rules fires on its condition and not otherwise (moves only on fresh prices; consensus changes with and without the NO TRADE/WAIT setting; invalidation from the text, then from the plan stop, and not after a newer neutral call; news by topic and age; a release before and after the actual, and one whose time is unconfirmed; structure only on a change); one alert per event; a failing rule does not stop the others; switched-off rules stay quiet; alerts cannot be edited or deleted; read bookmark never moves back; schedule entry | **10 passed** |
| Whole backend suite | **300 passed** (35 skipped) |
| Browser: real stack (feed and rules served; writes refused cross-origin, without an origin, on other paths, and with invalid values; a real rule change saved and reverted) and mocked UI data (bell count, dropdown, mark read; history; a rule change refused and then saved) | **29 passed** (2 skipped) |
| Rebuilt stack: the scheduler sends `hq.alerts.scan` every minute and the paper worker runs it (0 alerts: the sandbox has no live data) | **Pass** |

Also fixed: a Phase 6 test of the refresh before a run depended on the time of day (H4 is stale too at some
hours); it now accepts both.

### Not yet verified: please read

- **No real alert has been raised yet.** On your PC, alerts from the last 6 hours of stored data may appear in
  the first minute after the update (for example a paper order refusal or a consensus change).
- **News topics are keyword tags on the headline**, not an assessment of impact; a "missile" headline about an
  old event still matches. That is why the rule also limits how recent the headline is.
- **The invalidation level is read from Claude's own words.** When its invalidation names no price, the plan's
  stop is used; when there is neither (a NEUTRAL call, or no plan), this rule cannot fire.
- **Economic releases:** FRED gives release dates only. The "due soon" alert uses the standard 08:30 New York
  time and says it is unconfirmed; the "released" alert needs a calendar provider that supplies actual figures,
  so it cannot fire on your setup.
- **Sound and desktop notifications are not built**; the bell updates every 30 s while a dashboard page is open.

---

## Phase 7: Prediction accountability (started 2026-12-04, at the user's request)

The user asked that every final judgement carry a timeframe, and that the market's outcome be measured
against it.

### Implemented

- **Fixed horizons.** Claude and every analyst now choose a horizon of `4h`, `1d`, `3d` or `1w` (it was loose
  text: "intraday", "1-3 days", "1-2 weeks"). Each is told that its call will be checked against the real
  price at the end, and how. The dashboard shows the horizon with the exact time of the check. Older stored
  judgements are checked at the end of their stated range (intraday → 1 day, 1-3 days → 3 days,
  1-2 weeks → 1 week).
- **Scoring** (`app/predictions/`, task `hq.predictions.score` every 5 min on the paper worker; stored data
  only, no API calls). When a horizon has ended (plus 20 min for the closing bars to sync):
  - price then = the close of the last M5 bar before the judgement; price at check = the close of the last M5
    bar before the end of the horizon (M15 if there is no M5);
  - **no-move band** = half the average hourly range over the 24 hours before the judgement;
  - the market went up, down, or stayed flat; bullish is right only on up, bearish only on down, neutral only on
    flat;
  - for team proposals with a plan: whether the stop or the target was reached first (a bar reaching both counts
    as the stop).
- **What is scored:** Claude's verdicts; the team's proposal (the decision before any veto), approved and
  vetoed alike, so the page shows whether vetoes helped; every analyst report, original and revised. NO TRADE
  states no direction and is not scored. A judgement with no stored price near its start or end is recorded as
  "not checked" with the reason (after waiting 6 h for delayed data).
- **Stored once, never changed:** `prediction_outcomes` (migration 0009) is append-only, with one row per
  judgement enforced by the database.
- **Feeds the vote.** Once an analyst has 20 checked final views (its revised view when the debate changed it),
  its record replaces the neutral placeholder: accuracy = (1 + right) / (2 + checked), and calibration =
  1 − Brier score. Below 20, every analyst still weighs the same. The record used is stored with each vote, so
  decisions still recompute exactly.
- **Paper positions are held for the decision's horizon** (instead of always 72 h), so a paper trade lives
  exactly as long as the judgement it came from.
- **Dashboard** (Performance Analytics → Prediction accuracy): hit rates for Claude, team proposals, approved
  and vetoed proposals (with target-first or stop-first), each analyst (and whether its record counts in the
  vote yet), Claude's confidence against how often it was right, waiting checks and the next one, and the
  recent checks with prices, move, band and result.

### Tested (sandbox, simulated prices and judgements)

| Test | Result |
|---|---|
| Unit: exact check times and legacy labels; band; up/down/flat and right/wrong; which level came first (and the tie rule); Brier and calibration bins; record ignored below 20 views; the record reaching the vote weights | **7 passed** |
| Real Postgres: bullish 4 h right, bearish 1 d wrong, neutral wrong on a 10-dollar move, 1-week call left waiting; approved BUY right with the target reached first; vetoed SELL wrong (the veto was right); an analyst's original wrong and revised right, with the revised one counted; scoring twice adds nothing; outcomes cannot be edited or deleted; no price → "not checked"; NO TRADE not scored; schedule entry | **4 passed** |
| Whole backend suite | **275 passed** (35 skipped) |
| Browser: real stack (accuracy endpoint read-only, page shows the real empty record) and mocked UI data (tiles, analyst records, calibration, recent checks, the veto note); Claude's horizon shows its check time | **26 passed** (2 skipped) |
| Rebuilt stack: the paper worker runs `hq.predictions.score` | **Pass** |

### Not yet verified: please read

- **No real judgement has been checked yet.** After the update, judgements stored since about 3 December on your
  PC are checked as soon as their horizon has ended (NEUTRAL / WAIT decisions and the analyst reports; Claude's
  verdicts so far were NO TRADE, which is not scored). New ones follow 4 hours to 1 week after each run.
- **The vote weights will start to move on their own** once an analyst has 20 checked views. With hourly runs
  that can be within a few days. The Consensus Centre's votes table shows each weight's components.
- **Analyst confidence is not a probability** (they are told it is strength of evidence), so their Brier scores
  are rougher than Claude's.

---

## Phase 6: Paper trading (started 2026-12-04)

### Implemented

- **A virtual account** (`paper_accounts`): starting balance from `PAPER_STARTING_BALANCE` (10,000 USD). It
  is created the first time the paper worker runs or the page is opened, with the cost assumptions of that
  moment stored on it. Decisions made before the account existed are not traded.
- **Orders come only from approved decisions.** Every minute the paper worker (`hq.paper.tick`, stored data
  only, no API calls) turns each new **approved** BUY/SELL into an order. NO TRADE, NEUTRAL / WAIT and vetoed
  proposals create nothing. AI recommendations (`consensus_reports`) and simulated trades (`paper_orders`,
  `paper_positions`) are separate tables.
- **Refusals are recorded with the reason**, never silently dropped: decision older than 20 min when seen;
  a position in the same direction already open (one position at a time); price already past the stop or
  target at the fill; reward:risk at the fill price below `RISK_MIN_RR`; size below 0.01 oz; no price
  within 30 min (market closed). An approved decision in the **opposite** direction closes the open
  position and opens the new one.
- **Execution model** (`app/paper/engine.py`):
  - fill at the first price stored **after** the order plus a 2 s delay, never at an earlier or touched price;
  - buys at the ask, sells at the bid. Twelve Data has no bid/ask, so a configured spread (0.35 USD/oz) is
    used; a real bid/ask is used where the source has one. Slippage is 0.10 USD/oz per market or stop fill;
  - **stops are stop-market orders**: if a bar opens beyond the stop, the fill is that open, not the stop;
  - targets need trading through by 0.10 USD (a touch does not fill); a bar opening beyond the target fills at
    that open;
  - when one bar reaches both, the stop is assumed; bars from before the fill are ignored;
  - closed after 72 h if neither level is hit;
  - financing at each 17:00 New York rollover (long 0.40, short 0.10 USD/oz per night; Wednesday ×3);
  - commission configurable (0 by default: spot-gold CFD brokers usually charge through the spread);
  - **partial fills are not modelled** (all-or-nothing; paper sizes are a few ounces). Stated on the page.
- **Sizing:** 1% of the current balance at risk, counting exit spread and slippage; capped at 10× leverage;
  rounded down to 0.01 oz.
- **History is frozen in the database:** an order can change only while pending and a position only while
  open; nothing can be deleted; one order per decision and one open position per instrument are unique
  indexes; a filled order without a price, or a closed position without its result, is refused.
- **Events:** each entry, exit and refusal is written to `system_events` (source `paper`) for the alerts
  system.
- **API** (read only): `GET /api/v1/paper/account | positions | orders | performance`.
- **Pages:** Paper Trading (account, open position with floating P&L, every order including refusals and
  their reasons, closed trades with costs and R, the assumptions); Performance Analytics (trades, win rate,
  profit factor, net P&L, drawdown, average R and planned R:R, equity and drawdown curves, costs); the
  Overview's "Active paper positions" panel. Prediction accuracy and per-analyst performance are Phase 7.

### Tested (sandbox, simulated prices and decisions)

| Test | Result |
|---|---|
| Execution model unit tests: no fill on a price seen before the order arrives; bid/ask sides and slippage; target touch vs. trade-through; **price gaps through a paper stop-loss** (long and short); stop without a gap; stop and target in one bar; bars before the fill ignored; time exit; short target; rollovers (Wednesday ×3, no weekends); sizing (risk, leverage cap, minimum); P&L cost breakdown; metrics (win rate, profit factor, equity curve, drawdown) | **14 passed** |
| Against the real Postgres: approved decision → order → fill after the delay → target hit after a touch was ignored; **gap through the stop** (loss −2.4 R against a planned −1 R); vetoed decision creates no order; stale decision refused; poor R:R at the fill refused; unfilled order expires; one position at a time, and an opposite decision reverses; finished rows cannot be updated or deleted; database refuses a second order per decision and a filled order without a price; switched off does nothing | **10 passed** (with the beat schedule check) |
| Whole backend suite | **260 passed** (35 skipped: live and environment-gated) |
| Browser: real stack (paper endpoints read-only through the proxy, pages and Overview panel show the real empty account) and mocked UI data (open position, refused order with reason, gapped stop, metrics, both curves drawn) | **24 passed** (2 skipped: environment-gated) |
| Rebuilt stack: the scheduler sends `hq.paper.tick` every minute and the paper-trading-worker runs it (empty account, no actions) | **Pass** |
| Screenshots of the Paper Trading and Performance pages | Checked |

### Not yet verified: please read

- **No paper trade has been made on real prices.** Every decision so far has been NO TRADE or NEUTRAL /
  WAIT. The first approved BUY or SELL on your PC will be the first real test.
- **Fills on your setup are coarse.** Twelve Data quotes arrive every 5 minutes and M5 bars every 10, so an
  order usually fills on the next quote, a few minutes after the decision, and stops and targets are
  checked on M5 bars. That is conservative, not flattering, but it is not tick-accurate.
- **The cost figures are assumptions**, not your broker's. Change the `PAPER_*` settings to match a broker
  you have in mind; the account keeps the assumptions it was opened with, and each position stores the ones
  it was traded with.
- **Real check so far (user's PC, 2026-12-04):** the Paper Trading page shows the 10,000 USD account and a
  real XAUUSD price (3639.45 at 07:19 GMT). The scheduler sends the paper check every minute and the candle and
  quote syncs run on time (07:31 M5/M15 and 07:33 M30/H1 stored, all valid).

### Data-quality grading and the refresh before a run (2026-12-04)

Two changes after a real run at 06:44 ended NO TRADE with the snapshot rejected (M15 and H1 stale). It most
likely ran as the PC woke or the stack restarted, before the next candle sync. The overnight logs were lost to a
rebuild, so this is not confirmed.

- **Refresh before a run:** before an analysis the agent worker checks the required inputs (M15, H1, H4, D1
  and, while the market is open, the quote). It fetches any that are stale, then checks again. A scheduled run
  whose data is still stale is skipped, with an `analysis.skipped` system event naming the inputs, instead of
  storing a NO TRADE made without any analysis. A manual run goes ahead and shows the problem.
- **Option (b), chosen by the user:** a stale **M5 or M30** series (read by no analyst) and **no news** are now
  *notes*: shown on the data-quality panel, but they no longer lower the snapshot to "warning", so they no longer
  block a trade. Problems with inputs the analysts read (W1, macro data) still make it "warning", which blocks a
  trade under the default `RISK_MIN_DATA_QUALITY=valid`. Decisions stored earlier recompute exactly as before;
  the change applies to new snapshots.
- Tests: stale M5 and no news become notes, not warnings; refresh fetches only what is stale (M15 and H1 after
  6 h, as in the real run) and the quote; a failed refresh reports what is still stale; nothing is fetched when
  fresh. **264 backend tests passed; 24 browser tests passed.** Not yet seen on a real wake from sleep.

---

## Phase 5: Gold dashboard (started 2026-12-04)

The spec's five items: live charts, gold intelligence, analyst monitoring, Debate Room, Consensus Centre. The
last two were built in Phase 4; the chart and timeframes in Phase 2. Phase 5 joins them up.

### Implemented

- **Chart** (Gold Intelligence): a marker on the bar of every stored team decision (BUY / SELL arrows; gold
  for a proposal the rules blocked; grey dot for no trade or wait), and the latest proposed entry, stop and
  target as price lines (dashed and labelled "not approved" unless approved).
- **Gold Intelligence:** the team decision (with Claude, the vote, the plan and the reasons) beside Claude's
  full verdict, and a **data-quality panel**: the latest snapshot's status, each blocking problem and warning
  in plain words (marking whether a timeframe is required, optional, or not read by the analysts), and a
  table of every input's freshness and validation.
- **Analyst monitoring** (AI Analyst Team page, `GET /api/v1/analysis/XAUUSD/monitor`): the schedule and an
  estimate of the next run, today's runs and spend, a **positions grid** (each analyst's final position in
  each of the last 24 runs, with confidence; a ring where the debate changed it; the decision underneath),
  and a **run history** (duration, decision and what was proposed, Claude, debate size, calls, cost, and any
  problems: withdrawn roles, failed debate turns, analysts not reassessed, failed calls, fallback models).
- **Overview:** the team decision, analyst runs (last, next, today's spend) and data quality come first.
- **No-trade reason names the inputs:** "data quality 'warning' is below the minimum 'valid'" now ends with
  the snapshot's problems, e.g. "(candles_M5:stale)". Decisions stored earlier keep their exact wording, so
  they still recompute identically.

### Tested (sandbox)

| Test | Result |
|---|---|
| Backend suite in the stack (adds: monitoring view of a real workflow run, data-quality reason wording old and new) | **237 passed** (35 skipped: live and environment-gated) |
| Browser: real stack (monitor endpoint read-only through the proxy; Overview, Gold and Analyst pages show real states, no placeholders) and mocked UI data (positions grid, run history problems and cost, data-quality explanations, plan legend) | **21 passed** (2 skipped: environment-gated) |
| Screenshots of the Gold page (markers, dashed plan lines), Analyst monitoring and Overview | Checked |

### Not yet verified: please read

- **Nothing has been seen with your real data yet.** The sandbox has no market data, so its runs all abort.
- **The next-run time is an estimate** from the last scheduled run: Celery beat keeps its own timer, which
  restarts whenever the scheduler container restarts.
- **Decided 2026-12-04 (user): optional inputs no longer block trading.** See "Data-quality grading and the
  refresh before a run" under Phase 6.

---

## Phase 4: Debate and consensus (started 2026-12-03)

### Implemented

- **LangGraph workflow** (`app/agents/graph.py`, `langgraph==1.2.22`): prepare → analyse → Risk Officer → Strategist → debate rounds → reassessment → weighted vote → Claude → decision. Each node stores its output before the next starts. See docs/ARCHITECTURE.md 8c.
- **Debate** (`app/agents/debate.py`): held when the Strategist names a disagreement or the team is split. Round 1: the analysts in the disagreement and the Risk Officer; later rounds: whoever was challenged. Every message names its target, its stance and at least one real evidence id. Bounded by `DEBATE_MAX_ROUNDS` (2), `DEBATE_TOKEN_BUDGET` (80,000) and the run's time budget.
- **Reassessment:** each specialist in the debate maintains, revises or withdraws. Revisions are new rows (`stage = revised`); originals are never changed.
- **Weighted voting** (`app/consensus/voting.py`): accuracy, calibration, evidence, freshness and timeframe weights; a fact cited by several analysts counts once in total. Accuracy and calibration use a neutral prior until Phase 7 records outcomes.
- **Decision** (`app/consensus/decision.py`): Claude's direction, graded by the vote (STRONG BUY to STRONG SELL, NEUTRAL / WAIT, NO TRADE). NO TRADE whenever a gate fires (data quality, too few votes, too much disagreement, critical news during the run, data stale at decision time) or the vote strongly opposes Claude.
- **Risk veto:** a BUY/SELL proposal is refused for poor reward:risk on that side, an event blackout, extreme volatility, or the Risk Officer rating it unacceptable. Vetoed means NO TRADE; database checks stop a vetoed or incomplete proposal from being stored as approved.
- **Storage:** `debate_messages`, `votes` and `consensus_reports` (migration 0006), all append-only. Each consensus stores every input, and `GET /api/v1/consensus/verify/{id}` recomputes it.
- **API:** `/consensus/XAUUSD/latest`, `/consensus/XAUUSD/history` (marks changes), `/consensus/verify/{id}`.
- **Pages:** Debate Room (conversation by round with the cited facts, positions before and after, reassessment reasons, final vote) and Consensus Centre (decision, vote shares, weights per analyst, trade plan, risk assessment, reasoning steps, history, reproducibility check).

### Tested (sandbox)

| Test | Result |
|---|---|
| Consensus maths, pure (26): all bullish, all bearish, evenly divided, shared evidence counted once, estimates / stale inputs / timeframe weights, withdrawn analysts, neutral accuracy prior, Claude against the vote, Claude NEUTRAL / NO_TRADE, Claude unavailable, every veto rule, short-side reward:risk, no opportunity, each no-trade gate, everyone withdrawn, reproducible after a JSON round trip, grade thresholds | **Pass** |
| Workflow against the real Postgres with **simulated** model replies (13): split team debates (2 rounds, evidence-cited messages, right speakers), reassessment stored beside the originals, votes use revisions, a revision and a withdrawal change the vote, no debate without disagreement, max rounds and token budget stop the debate, risk veto enforced (and refused by the database when forced), an approved proposal when the rules pass, Risk Officer veto, critical news during the run, data stale at decision time, models and Claude unreachable mid-run, rejected snapshot, append-only tables, tampered inputs detected | **Pass** |
| Whole backend suite in the stack | **236 passed** (35 skipped: live and environment-gated tests) |
| Real stack: a run requested through the API ran on the Celery worker through LangGraph, aborted correctly (the sandbox has no gold data), stored a NO_TRADE consensus with its reasons, and `/consensus/verify` reported it identical | **Pass** |
| Browser tests, including the Debate Room and Consensus Centre against the real stack, and a stored debate and vetoed decision rendered with mocked API data | **18 passed** |

### First real run (user's PC, 2026-12-04, live test: no Claude)

- 7 specialists on `gpt-5-mini`: 3 bullish (technical, news, liquidity), 4 neutral. The Risk Officer rated a trade unacceptable (event blackout, reward:risk).
- Debate: 3 disagreements, 2 rounds, 10 messages with real evidence ids, about 81,000 tokens. It ended at the round limit.
- Decision: NEUTRAL / WAIT (weighted score +0.23 < 0.25; disagreement 0.49). No proposal, so no veto to apply. Recomputed: identical.
- Started 00:04:43, decided 00:16:10 UTC: about 11.5 minutes.

**Defects found and fixed:**
1. **The reassessment shared the debate's token budget.** The debate used it all up, so only the Technical Analyst reassessed and every other debater kept its original view without being asked. The page did not show this. Fixed: the budget now covers the debate only, and each debater always gets one reassessment call. The Debate Room now lists anyone who did not reassess, and why.
2. **The Technical Analyst (bullish) argued against bullish continuation in its first message**, then kept its bullish view. The debate prompt now states the speaker's own position and forbids arguing against it; a change of mind must be a concession.

**Display fixes:** the votes table said "(revised)" for an analyst that kept its view; it now says maintained, revised or withdrew. When no trade is proposed, the risk panel now says the veto had nothing to review, instead of "No veto or no-trade rule triggered" beside a Risk Officer rating "unacceptable".

### Second real run (user's PC, 2026-12-04, after the fixes, with Claude)

- All 7 debaters reassessed (all maintained their views); the token-budget defect is fixed on real data.
- Claude: NO_TRADE at 50%. Weighted vote: NEUTRAL / WAIT (84% neutral, 16% bearish; score -0.10; disagreement 0.37).
- Decision NO TRADE: the no-trade rule fired because data quality was "warning" (minimum "valid"). Recomputed: identical.
- One debate turn on `gpt-5-mini` spent its whole 6,000-token allowance on reasoning and returned nothing; the router fell back to the local model, which answered (388 s). 1 of 87 calls; limit left unchanged.
- **Real cost per run** (from the usage page): about $0.03 for the 9 reports, $0.04 for the debate and reassessment, $0.13 for Claude: **about $0.20**. Hourly while the market is open: about $4-5 a day.
- Still to check: the transcript (no analyst arguing against its own position), and what the data-quality warning was. If such warnings are routine, the data-quality rule would block almost every trade.

### Defect found in the second run: event blackout at the wrong time (fixed)

- The risk engine showed "next high-impact event in -0.6 h" at 00:35 UTC while the analysts called NFP imminent. FRED gives release **dates** only; they were stored at 00:00 UTC and the hours-to-event ignored that, so the 2-hour blackout ran around midnight and missed the real 08:30 New York release (13:30 UTC in winter).
- Fixed: all four FRED releases (CPI, NFP, GDP, PCE) are placed at their standard 08:30 New York release time (daylight saving handled) and still marked as not confirmed by the source; migration 0007 moves the stored events. Tested on the real Postgres (an event at 00:00 moved to 13:30 UTC) and in the provider tests. Past events now read "x h ago".
- This affected Phase 3 too: every run's event blackout until now was keyed to midnight.

### Not yet verified: please read

- **No real run since the two fixes, and none with Claude yet.** The live test skips Claude; a scheduled or manually queued run includes it.
- **No real vetoed proposal yet.** It needs a run whose decision is BUY or SELL and that breaks a risk rule.
- **Debate quality** is unknown: validation guarantees real evidence ids and the right structure, not good arguments.
- **Analyst accuracy and calibration** have no outcomes yet (Phase 7), so those weights are equal for everyone.

### Deviations from the design doc

- Claude decides the direction and the weighted vote grades and cross-checks it (decided earlier at your request); the spec's step 8 has the vote alone decide.
- The Risk Officer and the Strategist do not vote: the Risk Officer has the veto, the Strategist coordinates.
- A crashed run is not resumed from its last node; it is marked interrupted and the next run starts fresh.

---

## Phase 3: AI analyst team (started 2026-12-03)

Model choice (decided by you, 2026-12-03): first **the analysts on the local model** (`mistral-nemo`, free) with **Claude as the final judge**. After the speed test below you added **OpenAI `gpt-5-mini` for all analyst roles** (`CLOUD_LLM_ENABLED=true`, `ANALYST_MODEL=openai`, `STRATEGIST_MODEL=openai`), with the local model (`qwen2.5:7b`) as the fallback. Claude stays the final judge.

### Implemented

- **Deterministic analysis** (`app/analysis/indicators.py`): EMA 20/50/200, RSI, MACD, ATR, swing structure, support/resistance, Fibonacci, candlestick patterns, breakouts and false breakouts. Also equal highs/lows, sweeps, fair value gaps, displacement and order blocks, realised volatility, z-score, correlations, and returns after a given condition, each with a t-statistic. The models interpret these numbers; they never calculate them.
- **Evidence catalogue** (`app/analysis/evidence.py`): turns the stored data into numbered facts (about 80-120 for gold), each with a stable id, its source and when it was observed.
  - Groups: price, technical (H1/H4/D1/W1), liquidity (H1/H4/D1), quant, FRED macro (including CPI and PCE year-on-year and payroll changes), intermarket correlations with real yields, nominal yields and the dollar, high-impact events, headlines, sentiment proxies, and risk.
  - Inferred liquidity zones and small-sample statistics are flagged as estimates. Headlines are flagged as untrusted text.
  - Anything unavailable is listed so the model is told, rather than left to guess. Examples: no volume, no positioning or COT data, no Bitcoin or equities, no ICE DXY.
- **The nine roles** (`app/agents/roles.py`), each with the mandate from the spec and its own slice of the evidence.
  - The seven specialists (Technical, Fundamental, News, Sentiment, Quantitative, Liquidity, Intermarket) each run independently and never see another report.
  - The **Risk Officer** then reviews the specialists' views. Its numbers come from a deterministic risk engine: stop distance (1.5 x H4 ATR), reward:risk for a long and a short to the nearest H4 level, position size at 1% of a 10,000 USD reference account, the historical 5-day adverse move, hours to the next high-impact event, and the configured veto conditions. Its bias is always neutral.
  - The **Chief Strategist** reads all eight reports along with a vote count computed in code.
- **Structured reports** (`app/agents/analyst.py`, `strategist.py`): JSON enforced by the model's output schema.
  - The schema limits evidence ids to the role's own catalogue, so a local model cannot even write an unknown id.
  - Validation checks again: ids, confidence 0-100, key levels within 20% of the price, a directional view must cite support, and the Risk Officer must stay neutral.
  - Stored evidence statements come from the catalogue, not the model's wording.
  - A reply that fails validation gets one correction attempt, then the role is recorded as **withdrawn** with the reason.
  - The Strategist is rejected if it hides a split (bullish and bearish analysts with no disagreement listed) or claims a strong consensus the count does not show.
- **Model registry and router** (`app/llm/models.yaml`, `registry.py`, `router.py`, `providers.py`).
  - Adapters for Ollama (structured outputs), Anthropic and OpenAI-compatible endpoints.
  - Models are assigned per role from `.env` (`ANALYST_MODEL`, `STRATEGIST_MODEL`, `ROLE_MODELS`), with a fallback list.
  - Unapproved models are never called. Cloud models also need `CLOUD_LLM_ENABLED=true`. A role pointed at a model it may not use fails visibly instead of switching.
  - Only one local generation runs at a time (a Redis lock).
  - **Every attempt** is recorded in `model_usage`: tokens, latency, estimated cost and outcome. Claude's verdicts are recorded there too.
- **Team run** (`app/agents/team.py`): snapshot → evidence → 7 specialists → Risk Officer → Strategist → Claude's verdict, which now receives all nine reports and the risk engine's numbers.
  - A rejected snapshot aborts before any model call.
  - A time budget (90 min) withdraws any roles not yet started.
  - The run, the evidence it used and each report are stored. Reports and usage are append-only.
- **Schedule:** one team run every 60 min while the market is open, replacing the standalone hourly verdict, so Claude is still called at most once an hour. The Celery visibility timeout was raised to 5 h so a slow run is never started twice.
- **API:** `GET /analysis/{symbol}/latest`, `/analysis/{symbol}/runs`, `/analysis/runs/{id}` (with the full evidence), `POST /analysis/{symbol}`, `GET /llm/models` (registry, whether each model is installed, role assignments), `GET /llm/usage`.
- **Dashboard:** the **AI Analyst Team** page shows:
  - nine report cards, each with bias, confidence, model and evidence (estimates labelled);
  - the strategist's disagreements and challenges;
  - the risk engine;
  - Claude's verdict.

  The **Model Management** page shows role assignments, the registry, whether each model is installed or has its key, and usage over 24 h. The browser cannot start a run (the proxy is read-only).
- **Migration 0005:** `analysis_runs`, `analyst_reports` (append-only), `model_usage` (append-only), and `judge_verdicts.run_id`. Upgrade tested.

### Tested (sandbox)

| Test | Result |
|---|---|
| Indicator maths against hand-worked values (EMA, RSI, MACD, ATR, swings, structure, levels, Fibonacci, five candle patterns, breakouts, FVG fill, sweep, equal highs, displacement, correlation, volatility, the small-sample label): 18 | **Pass** |
| Router and validation, with simulated replies (approval rules, no cloud without `CLOUD_LLM_ENABLED`, repair then fallback, failures recorded, cost estimate, busy lock, Ollama and OpenAI-compatible request format and error mapping, id restriction, every rejection rule, untrusted headlines, strategist split rules): 27 | **Pass** |
| Full team run against the real Postgres, with **simulated** model replies: 9 reports stored, specialists independent, statements from the catalogue, usage recorded, judge receives reports and links its verdict, reports append-only, repair, **model down** (all withdrawn, judge still rules and is told), rejected snapshot (no model call), time budget: 7 | **Pass** |
| Whole backend suite in the stack | **192 passed** |
| Real stack: `POST /analysis/XAUUSD` runs on the agents worker, and the beat schedule contains `analysis-XAUUSD` | **Pass** (aborted correctly: the sandbox has no gold data) |
| Browser tests (Playwright), including the analyst and model pages against the real stack, and a stored run rendered with mocked API data | **17 passed** |

### Verified on the user's PC (2026-12-03, Windows, no GPU)

| Test | Result |
|---|---|
| Local `mistral-nemo` (12B), whole team: Ollama ran 100% on CPU, about 1.5 tokens/s | 3 of 9 valid (intermarket, quant, risk), each 6.5-9.5 min; the other 6 hit the 600 s limit. **Too slow to use.** |
| Local `qwen2.5:7b` | Downloaded and installed; the test was stopped before it finished when OpenAI was added. Not measured. |
| OpenAI `gpt-5-mini`, whole team (`tests/live/test_live_ollama.py` run, plus the Model Management usage table) | **9 of 9 valid on the first attempt**, 16-33 s per role (about 4 min per run), $0.025-0.042 per role, about $0.03 per run. |

What is still not verified:

- **Report quality.** Validation stops invented evidence and malformed output, but not weak reasoning. Claude reads every report as an argument to check, and is told the analysts are smaller models.
- **Local fallback speed.** If OpenAI fails, the role falls back to `qwen2.5:7b` on the CPU, which may take several minutes per role or time out.
- **Data sent to OpenAI.** Each analyst call sends that role's evidence (prices, macro data, events, headlines) to OpenAI, billed to your key.

### Deviations from the design doc

- **The analysts run on a cloud model (OpenAI), not locally**, because the user's PC has no GPU. The spec's exit test asked for a local model; a local model still works and is the fallback, and switching back is one line in `.env` (`ANALYST_MODEL=local-default`).
- The model registry is a YAML file and role assignments come from `.env`, rather than database tables. This keeps them simple to edit and audit until the Settings page exists (Phase 8).
- LangGraph is not used yet. A Phase 3 run is a fixed sequence; the graph arrives with the debate loop in Phase 4 and will reuse these same steps.
- `analysis_runs` rows are updated while a run is in progress (status, finish time). Reports and usage are append-only.

---

## Claude as the final judge (requested 2026-12-03)

You asked for Claude to make the final judgement of market direction. It is built now, ahead of Phases 3-4, and the design is recorded in `docs/ARCHITECTURE.md` section 8a.

### Implemented

- **Judge** (`app/agents/judge.py`): builds a fresh snapshot, sends it to Claude (`claude-opus-5-5`, effort `high`) and receives a schema-enforced verdict: direction (BULLISH, BEARISH, NEUTRAL or NO_TRADE), confidence, horizon, summary, drivers, risks, invalidation level and data concerns.
  - Context sent: latest quote and daily change; H1 (48), H4 (60), D1 (60) and W1 (26) candles with their freshness; FRED macro; high-impact events in the next 48 h; up to 25 headlines; the data-quality report.
  - Headlines are delimited and the judge is told not to follow instructions inside them.
  - Server-side refusal fallback is on (`fallbacks: "default"`).
- **Safety and honesty gates:**
  - A rejected snapshot records NO_TRADE **without calling Claude**.
  - A refusal, truncated reply, invalid output (including confidence outside 0-100) or API failure is stored as an error with direction NO_TRADE.
  - Verdicts are append-only, with the model that actually answered, token usage and the request id.
- **Cost controls:** at most 24 calls per UTC day (configurable); hourly while the market is open, paused when it is closed; the dashboard can only read verdicts, never trigger one.
- **API:** `GET /api/v1/judge/{symbol}/latest`, `GET /api/v1/judge/{symbol}` (history), `POST /api/v1/judge/{symbol}` (queue one now).
- **Dashboard:** "Claude's judgement" panel on the Overview (replacing the consensus placeholder) and on the Gold page (with drivers, risks and data concerns).
- **Migration 0004:** `judge_verdicts`, append-only, with checks on direction and confidence. Tested upgrading and downgrading.
- **Dependency:** `anthropic==2.16.0` (current release). `pip-audit`: no known vulnerabilities.

### Tested

| Test | Result |
|---|---|
| Integration tests against Postgres with a **simulated** Claude client (15): not configured; disabled; rejected inputs give NO_TRADE with no API call; verdict stored with the exact request sent (model, effort, schema, fallback, injection guard, data blocks); refusal, max tokens, confidence 150, non-JSON, wrong schema, empty reply and connection failure all become NO_TRADE errors; invalid key mapped; daily cap stops calls; verdicts append-only; schedule only when an interval is set | **Pass** (our handling only; not evidence of a real Claude call) |
| API endpoints against the running stack: latest verdict, 404 for unknown symbols, 401 without the key | **Pass** |
| **Live:** the real Anthropic API rejects an invalid key, and the judge maps that to `auth_error` | **Pass** |
| E2E: judge panel shows a real state; the browser proxy refuses POST to the judge; a stored verdict renders with confidence, invalidation, data concerns and calls used (mocked response, rendering only) | **Pass** |
| Full suite after the change: 137 backend tests (24 live tests skipped without keys), 5 live tests run without keys, 15 E2E | **Pass** |

### First real run (user's Windows PC, 2026-12-03)

- **Working with real data:** Twelve Data quotes and M5–H1 candles (XAUUSD 3746.56), Finnhub news, Ollama with `mistral-nemo:latest`, all four workers. This is the first evidence of a real XAUUSD provider and real news.
- **The judge correctly refused to run:** the snapshot was rejected because H4/D1/W1 had no data, so NO_TRADE was recorded and no API call was made.
- **Cause, fixed:** those timeframes sync every 2 h (credit budget), so a fresh install waited up to 2 h for them. Now, when the scheduler starts, it back-fills every empty series straight away (waiting out the per-minute credit limit if needed) and refreshes FRED, news and calendar once, so the provider panel no longer shows results left over from before the keys were added. 2 new tests.
- A missing series is no longer reported twice ("missing" and "invalid").
- FRED showed "not configured" on that machine: its key was not being read from `.env`.

### Verified with real data (user's Windows PC, 2026-12-03)

| Check | Result |
|---|---|
| Live tests: Twelve Data XAUUSD candles M5, M15, M30, H1, H4, D1, W1 (each series passes validation and is fresh) and the quote | **Pass**. This also settles the open question about Twelve Data's 4-hour bar alignment: it matches. |
| Live tests: FRED 10-year yield; Finnhub news sourced and timestamped | **Pass** |
| Live tests: invalid-key mapping for Twelve Data, OANDA, FRED, Finnhub and Anthropic | **Pass** |
| Finnhub economic calendar | **Not in the user's plan** (`access_denied`; the test is skipped by design). FRED release dates are used instead, and the NFP release showed in the events panel. |
| OANDA tests | Skipped: no OANDA token (not used) |
| Startup back-fill | Worked: H4, D1 and W1 filled within a minute of startup |
| First real Claude verdict | NO_TRADE, 45% confidence, with reasoning grounded in the stored data |
| Twelve Data credits used by startup and back-fill | 22 of 800 for the day |

### Limitations: please read
- **Claude now reads the analyst team's reports** (Phase 3) when a team run calls it. A standalone verdict, used only when the team is off, judges the raw data alone, and the prompt says so.
- **The verdict is only as good as the data.** With Twelve Data's free plan, the quote can be up to 5 minutes old and only gold is synced.
- **Cost figures are estimates.** The stored token usage per verdict will show the real cost.
- **No track record yet.** Whether its calls are any good can only be measured once verdicts are scored against what the market did (Phase 7).

---

## Phase 2: Market intelligence

### Implemented

- **Provider adapters.** All are asynchronous, use GET only, and map each failure to a typed error: `auth_error`, `access_denied`, `rate_limited`, `unavailable`, `bad_response`, `not_configured`.
  - **OANDA v20** (read-only):
    - XAUUSD, XAGUSD and six major FX pairs.
    - Candles for M5, M15, M30, H1, H4, D1 and W1, with mid OHLC plus bid/ask closes. Daily and weekly bars are aligned to UTC (weeks start Monday).
    - Bid/ask quotes, with the account ID discovered automatically.
    - Each response is checked to be for the instrument and timeframe that was requested.
    - Volume is labelled as tick volume.
  - **FRED:**
    - 10 macro series: yields, real yield, breakeven inflation, Fed Funds, CPI, PCE, payrolls, unemployment, and the Broad Dollar Index. The dollar index is labelled as a DXY **proxy**.
    - A free calendar of US release *dates* for CPI, NFP, GDP and PCE. FRED gives no release times, so they show as "time TBC".
  - **Finnhub:**
    - News in the general and forex categories. Items without a source URL or timestamp are dropped. Markup and control characters are stripped, because news text is untrusted.
    - The economic calendar. Finnhub may restrict this to paid plans; if access is refused, that is shown as `access_denied` and the FRED calendar remains in use.
- **Validation:** `app/data/validation.py` contains pure functions that check:
  - OHLC consistency, positive prices and crossed spreads.
  - Missing values, future timestamps and misaligned timestamps.
  - Duplicate timestamps.
  - Gaps, judged against a trading-session model: weekend closures and the daily metals break are expected gaps.
  - Suspicious spikes, which are flagged and never auto-deleted.
  - Freshness, taking market closures into account: a series is "fresh", "stale", "missing" or "market closed".
  - Quote staleness.
  - Instrument identity.
  - Discrepancies between providers (`compare_providers`). This check is built, but there is only one price provider so far.
- **Storage:** migration `0002` adds:
  - `instruments` (seeded).
  - `candles` and `quotes` as TimescaleDB hypertables.
  - `macro_observations`, `news_items` and `economic_events`.
  - `market_snapshots`, which is append-only and enforced by a trigger.

  How records are kept:
  - Each record stores its provider, retrieval time and validation status.
  - Complete candles are never overwritten. Incomplete bars are updated when they complete.
  - Rejected bars are kept for audit but never served.
  - News is de-duplicated by normalised headline.
  - Calendar entries are updated when actual figures are released.
- **Market snapshot builder:** implements workflow steps 1–2. It assembles every timeframe, the latest quote, macro data, high-impact events in the next 48 h and relevant news into one immutable snapshot with a `data_quality` report. Its status is set to **rejected** when required inputs are missing or stale while the market is open, so analysis will refuse to run on bad data.
- **Scheduling:** Celery beat runs:
  - quotes every 15 s;
  - M5/M15 candles every 60 s, M30/H1 every 5 min, H4/D1/W1 every 15 min;
  - news every 5 min;
  - the calendar hourly;
  - macro data every 6 h.

  On first run each series backfills 1,000 bars, then only new bars are fetched. Provider health is kept in Redis.
- **API:** `/api/v1/market/{instruments,timeframes,quotes,macro}`, `/market/candles/{sym}`, `/market/summary/{sym}`, `/market/snapshots/{sym}` (POST) and `/latest`, `/news`, `/calendar`, `/providers`, and `POST /sync/{job}`.
- **Frontend:**
  - A read-only server-side proxy (`/api/hq/*`) that accepts GET only, forwards an allowlist of paths, and keeps the API key on the server.
  - Gold Intelligence: candlestick chart with all 7 timeframes, a freshness and validation readout, live price, daily change, intermarket panel and upcoming high-impact events.
  - Live Markets, News Intelligence (topic filter, source links, publication times) and Economic Calendar (importance filter).
  - The Overview gains an XAUUSD panel, a data-provider status panel and an upcoming-events panel.
  - When there is no data, each page says which key to configure. Nothing is ever simulated.
- **Windows support:**
  - PowerShell versions of every script: `start.ps1`, `check_ollama.ps1`, `backup.ps1`, `restore.ps1`.
  - `.gitattributes` keeps LF line endings for shell, Python and Docker files.
  - The backend Dockerfile strips CRLF from the entrypoint in case a checkout converted it anyway.
  - Documentation now covers all three operating systems, including memory and GPU sizing.

### Update: Twelve Data as the default XAUUSD provider

OANDA issued only an MT5 demo login, which has no v20 REST API, so Twelve Data (which you have a key for) replaced it as the default price source. OANDA still works with `MARKET_DATA_PROVIDER=oanda`.

- **Adapter** (`app/data/providers/twelvedata.py`):
  - Candles for all seven timeframes from `/time_series`, and the last price from `/quote`. GET only; the key is sent in a header, never the URL.
  - Twelve Data reports errors either as an HTTP status or as HTTP 200 with an error body. Both are mapped to the typed errors (auth, plan, rate limit, unavailable, bad response).
  - Symbol and interval identity are checked on every response.
  - The forming bar is marked incomplete until its period ends. Weekly bars are relabelled to Monday 00:00 UTC.
  - Honest labelling: no volume (`volume_type = none`), and quotes are last prices (`quote_type = last`) with the spread shown as "n/a", never 0.
- **Credit budget** (`app/data/credits.py`): per-minute and per-day counts in Redis. A request that would exceed the plan is refused before it is sent and reported as `rate_limited`. Usage is shown in the provider panel.
- **Schedule:** fixed, staggered minutes (quote every 5 min; M5/M15 every 10 min; M30/H1 every 30 min; H4/D1/W1 every 2 h). About 680 credits on a full trading day for XAUUSD, inside the free plan's 800. Jobs pause 30 minutes after the market closes. The first run always backfills.
- **Snapshot:** a Twelve Data quote counts as stale after 420 s (it is polled every 5 min), versus 90 s for OANDA. Configurable with `QUOTE_MAX_AGE_SECONDS`.
- **Migration 0003:** adds `quotes.quote_type` and the Twelve Data symbols. Tested upgrading and downgrading.
- **Dashboard:** the source label, empty-state hints and the provider list follow the configured provider. Twelve Data's panel shows credits used.

### Tested

| Test | Result |
|---|---|
| Unit tests: adapter parsing and error mapping, timeframe and instrument mapping, "no trading endpoints" guard, validation rules (OHLC, future and misaligned timestamps, duplicates, gaps open vs. weekend, spikes, freshness, quotes, provider discrepancy, news), market hours including the summer-time shift, news de-dupe and topics. Twelve Data: parsing, error bodies sent with HTTP 200, identity checks, forming bar, weekly relabelling, batch quotes, key kept out of URLs, credit budget refusing before sending. 94 tests. | **Pass** |
| Integration tests against the running Postgres/Timescale stack: idempotent upserts, complete bars immutable, incomplete bars updated, rejected bars flagged, syndicated news de-duped, calendar actuals updated, snapshot **rejected when no data**, **accepted with fresh data**, **rejected when data goes stale**, snapshots append-only, hypertables present, API endpoints and input validation (404/422), last-price quotes served with no spread, quote age limit per provider, beat schedule per provider. 27 tests including the pipeline tests below. Each test is rolled back afterwards, so no test data is left behind. | **Pass** |
| Pipeline wiring test (sync job → adapter → validation → database → API), using **simulated** provider responses, for OANDA and Twelve Data: data stored and served; a provider outage or error body is recorded and produces **no** data; missing keys are reported; a closed market sends no requests once backfilled. | **Pass** (tests our plumbing only, not the providers) |
| **Live provider tests against the real hosts** (`api.twelvedata.com`, `api-fxpractice.oanda.com`, `api.stlouisfed.org`, `finnhub.io`): connectivity, and each provider's real rejection of an invalid key mapped to the right error type. | **4 pass** |
| Live tests that need real data (Twelve Data and OANDA candles for all 7 timeframes + a quote each, FRED 10Y yield + release calendar, Finnhub news + calendar): 19 tests | **Not run.** No keys in this session. |
| Playwright E2E against the real stack: provider panel, 7 timeframes, honest empty states, proxy allowlist (404 for non-allowlisted paths, 405 for POST), API key absent from proxy responses; the gold page names the real price source; plus **rendering** tests with API responses mocked in the browser (chart; last-price quote shows spread "n/a"). 13 tests in total. | **Pass** |
| PowerShell scripts run under PowerShell 7.4 (in a container, against the real stack): `check_ollama.ps1`; `backup.ps1` then `restore.ps1` with row count, migration and seed data preserved; `start.ps1` first run generates a 64-character API key and a 48-character DB password, writing `.env` with LF line endings and no BOM | **Pass** |
| Backend image built from a checkout whose files were all converted to CRLF: builds and migrates | **Pass** |
| `docker compose up`: all 9 services healthy; lint/format, `tsc`, `next build`; `npm audit` 0 vulnerabilities | **Pass** |

### Failed or fixed during the phase

- **News de-duplication counted duplicates as new inserts.** With SQLAlchemy 2.1, an ORM `INSERT … ON CONFLICT DO NOTHING` reports the client-side id even when nothing was inserted, and `rowcount` is -1. The integration test caught it. Fixed by executing on the Core connection with a literal `RETURNING`.
- **Old quotes were stored as permanently "rejected".** Ingest marked a stale quote as rejected, so the snapshot reported "missing" instead of "stale". Staleness depends on when data is read, so it is now evaluated by readers such as the snapshot builder, not stored with the record.
- **The beat schedule silently ignored new jobs** because of how Celery applies configuration. Fixed by building the whole schedule up front.
- **The Windows scripts failed under Windows PowerShell 5.1** (found on the user's first Windows run). With `$ErrorActionPreference = "Stop"`, any Docker stderr output, such as "daemon not running", aborted the script with a raw `NativeCommandError` instead of a clear message. The backup and restore scripts also passed arguments containing embedded double quotes, which 5.1 mangles. Fixed:
  - All scripts now use `Continue` with explicit `$LASTEXITCODE` checks.
  - `start.ps1` checks that Docker is running first and explains what to do if it isn't.
  - Restore runs from a script file instead of a quoted argument.
  - The earlier testing under PowerShell 7 did not reproduce the 5.1 behaviour, which is why this was missed.
- **Missing keys flooded the logs** with a warning every 15 s. They are now logged at debug level, and the dashboard shows the state.

### Limitations: please read

- **Twelve Data gives no bid/ask and no volume** for gold. Spread-based features (Phase 6 paper fills) will need a configured spread assumption or a second provider.
- **The free plan limits polling.** Quotes are up to about 5 minutes old, and only XAUUSD is synced by default.
- **OANDA (if used) needs a v20 API token**, which MT4/MT5 demo logins don't include, and XAU_USD availability depends on the account's region.
- **The Finnhub economic calendar is not in your plan** (confirmed 2026-12-03). Without it, the calendar shows only FRED's US release *dates*, with no times, forecasts or other countries.
- **FRED's dollar index is the Fed's Broad Dollar Index, not ICE DXY.** Yields are daily, not intraday.
- **Market holidays are not modelled.** On a holiday, missing bars appear as warnings.
- **Polling only, no streaming.** Quote latency is up to about 5 min with Twelve Data's free plan (15 s with OANDA).
- **Windows support was verified indirectly:** PowerShell 7 in a Linux container, and a CRLF build test. It has not been run on Windows itself, and Windows PowerShell 5.1 was not tested, although the scripts avoid 7-only syntax.

### Remaining

- You need to put real keys in `.env` and run the live test suite.

---

## Phase 1: Foundation

### Implemented

- **Design docs:** `docs/ARCHITECTURE.md` covers the architecture, directory layout, dependencies, full schema plan, agent interfaces, LangGraph workflow, voting maths, model routing and phase plan. `docs/API_SUBSCRIPTIONS.md` and `docs/OPERATIONS.md` cover providers and operations.
- **Docker Compose:** all 9 services (frontend, backend, agent-orchestrator, market-data-worker, news-worker, paper-trading-worker, scheduler, postgres, redis):
  - Each service has a health check.
  - Postgres and Redis use persistent volumes.
  - Logs are JSON with rotation.
  - Ports bind to localhost only.
  - Containers get `host.docker.internal` for reaching Ollama.
- **Backend (FastAPI):**
  - Settings come from environment variables.
  - **The backend refuses to start unless `TRADING_MODE=paper`.**
  - API-key auth fails closed if no key is set.
  - Logging is structured JSON.
  - Endpoints: `/health/live`, `/health/ready` (checks the DB, TimescaleDB version, migration revision and Redis), `/api/v1/system/{info,ollama,workers,events}`.
- **Database:**
  - Alembic migration `0001` enables TimescaleDB and creates `system_events` and `app_settings`.
  - A reusable `forbid_mutation()` trigger makes tables append-only. It is applied to `system_events` now and will be applied to all audit tables later.
- **Celery:**
  - One backend image serves four worker roles, each on its own queue. The `agents` queue has concurrency 1.
  - Beat sends a heartbeat to each queue. Each worker checks it can reach Postgres and writes a heartbeat key to Redis with a TTL.
  - Worker start and stop are recorded as system events.
- **Ollama client:** reports version, installed models, loaded models and whether the default model is present. It reports failures and never raises them.
- **Frontend (Next.js 16, React 19, Tailwind):**
  - Dark dashboard shell with all 12 navigation sections.
  - The "Research + paper trading only" badge is always visible.
  - The clock shows Africa/Accra and UTC.
  - The Overview page shows real platform, mode, Ollama and worker status and refreshes every 15 s.
  - Sections not built yet say which phase delivers them and show **no fabricated data**.
- **Scripts:** `start.sh` (generates secrets on first run), `check_ollama.sh`, `backup.sh`, `restore.sh` (TimescaleDB-aware).
- **Pinned dependencies:** `backend/requirements.lock` and `frontend/package-lock.json`.

### Tested (all in this sandbox)

| Test | Result |
|---|---|
| `docker compose up`: all 9 services reach `healthy` | **Pass** |
| Backend unit tests (config safety, auth, Ollama client parsing and failure handling, no-execution-code guard): 17 | **Pass** |
| Backend integration tests against the running stack (readiness, TimescaleDB enabled, append-only trigger rejects UPDATE and DELETE, every queue has a consumer, Ollama reachable from a container via `host.docker.internal`): 5 | **Pass** |
| Playwright E2E against the running stack (12 nav sections, paper badge, live health shown, no fabricated data, API key absent from browser HTML/JS): 5 | **Pass** |
| `TRADING_MODE=live` makes the backend fail to start | **Pass** |
| Ollama stopped: API returns `reachable:false` with the error and the dashboard shows "unreachable" | **Pass** |
| Backup, then restore: row count, TimescaleDB extension and migration revision all preserved | **Pass** |
| `pip-audit` on the locked backend dependencies; `npm audit` on the frontend | **Pass**: 0 known vulnerabilities |
| `ruff check` / `ruff format --check`, `tsc --noEmit`, `next build` | **Pass** |

### Failed or fixed during the phase

- The first `compose up` crash-looped the workers. Unpinned `kombu` had moved to a version that needs redis-py ≥ 6.1. Fixed by pinning the Celery stack and adding a full lockfile.
- The initial versions had known CVEs: Next 15 bundled a vulnerable PostCSS, and FastAPI 0.115 brought in a vulnerable Starlette. Upgraded to Next 16.4.6 and FastAPI 0.165, and both audits are now clean.

### Limitations: please read

- **Ollama:** the sandbox cannot download native Ollama or any model weights. Connectivity was tested against the official `ollama/ollama:0.5.4` container published on the host port 11434, which mimics native Ollama on macOS. **No model inference has been run.** Run `./scripts/check_ollama.sh` on the Mac to confirm.
- **Not tested on macOS or Docker Desktop.** Testing was on Linux Docker Engine 29, where `host.docker.internal` comes from `extra_hosts: host-gateway`.
- **Not done in Phase 1, though the spec lists them:** rate limiting, WebSockets and alerts. They are scheduled for the phases that first need them (WebSockets in Phase 5, rate limiting in Phase 8). Alerts were built on 2026-12-04.

### Remaining before Phase 2 can start

You need to choose and obtain credentials for at least one XAUUSD data provider (see `docs/API_SUBSCRIPTIONS.md`); the recommended starting point is an OANDA practice account plus a FRED key. You also need a news or calendar source; Finnhub's free tier is the suggested option.
