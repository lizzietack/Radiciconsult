# Operations

Every script exists in two versions: `scripts/*.sh` for macOS and Linux, and `scripts\*.ps1` for Windows PowerShell 5.1 or 7. On Windows, run a script with:

```powershell
powershell -ExecutionPolicy Bypass -File scripts\<name>.ps1
```

## Start / stop

macOS / Linux:
```bash
./scripts/start.sh
```
Windows:
```powershell
powershell -ExecutionPolicy Bypass -File scripts\start.ps1
```

The commands below are the same on every OS:

```bash
docker compose ps
```

```bash
docker compose logs -f backend market-data-worker news-worker
```

```bash
docker compose up -d             # apply .env changes (e.g. after adding provider keys)
```

```bash
docker compose down              # keeps data volumes
```

```bash
docker compose down -v           # DESTROYS database and redis volumes
```

## Data providers

- Status is shown on the dashboard Overview under **Data providers**, and is also available at `GET /api/v1/providers`. Possible states:
  - `not_configured`: no key in `.env`
  - `auth_error`: wrong key
  - `access_denied`: the endpoint isn't in your plan
  - `rate_limited`: the provider refused, or the app held a request back to stay inside your Twelve Data plan (the detail says which)
  - `unavailable`: network failure or a provider 5xx error
  - `bad_response`
  - `ok`
- To sync on demand, send `POST /api/v1/sync/{quotes|candles|macro|news|calendar}` with the `X-API-Key` header. With Twelve Data, a manual `candles` sync costs 7 credits per symbol (one per timeframe), so on the free plan run it at most once a minute.
- The market data provider is chosen with `MARKET_DATA_PROVIDER` (`twelvedata` by default, or `oanda`). Only the chosen one is polled and listed on the dashboard.
- On first run the candle sync backfills 1,000 bars per timeframe and instrument, then fetches only new bars.
- Run `DATA_SYNC_ENABLED=false` to stop scheduled syncing.
- Validation:
  - Bars that fail validation, such as inconsistent OHLC values, misaligned timestamps or future timestamps, are kept with `validation_status=rejected` so they can be audited, but are never served to analysis.
  - Gaps, spikes and stale feeds are flagged as warnings.
  - The trading-session model treats weekend closures and the daily metals break as expected gaps. **Market holidays are not modelled.** A holiday appears as a `missing_bars` warning, never as silently invented data.

## Other markets: forex (MT5) and crypto (Binance)

Gold is always on. On the **Live Markets** page you can switch on 7 forex majors and 4 cryptocurrencies.
A switched-on market gets its prices every minute (quotes) and every 5 minutes (bars), and its paper
position, prediction checks and alerts run like gold's. **Its analysis runs only when you press Run
analysis** on that page (one run at a time across all markets). Choose the market to look at with the
Market selector on the Analysts, Debate, Consensus and Paper pages.

**Crypto** needs nothing: prices come from Binance's public market data (USDT, no key).

**Forex** comes from your MetaTrader 5 demo account through a small read-only program (the bridge) on
the same Windows PC. One-time setup:

1. Install Python (64-bit 3.10 to 3.13), then open a new PowerShell:
   `winget install Python.Python.3.12`
2. Open MetaTrader 5 and log in to your demo account. Leave it open.
3. In the HQ folder, start the bridge and leave its window open:
   `powershell -ExecutionPolicy Bypass -File scripts\mt5-bridge.ps1`
   The first run creates `bridge\.venv`, installs the `MetaTrader5` package and adds
   `MT5_BRIDGE_TOKEN` to `.env`.
4. Restart the HQ once so it reads the token: `docker compose up -d`
5. On Live Markets press **Check bridge**. It should show your broker, "demo" and the server clock.
   Then switch a forex market on.

Notes:
- The bridge only reads prices. It has no code that places, changes or closes orders (a test checks
  this), it refuses anything but GET, and it needs the token. Your MT5 login and password stay in MT5.
- Bar times: MT5 reports them in the broker's clock. The bridge works out the offset from a fresh tick
  while forex is open (so the very first start at a weekend has to wait for Sunday evening) and
  converts to UTC. The HQ builds 4-hour, daily and weekly bars itself from hourly bars, on UTC
  boundaries, so they match gold's.
- If Check bridge says it cannot connect: make sure the bridge window is open; if it is, set
  `MT5_BRIDGE_HOST=0.0.0.0` in `.env`, restart the bridge and the HQ.
- If your broker names symbols differently (for example `EURUSD.m`), the bridge finds most
  automatically; otherwise set `MT5_SYMBOLS` in `.env`.
- Paper trading for these markets uses fixed cost assumptions (shown on the Paper page per market),
  not your broker's real spreads and swaps. P&L is in USD.

## Stall alerts

The **Stalled price feeds and workers** alert rule (Alerts page) warns when a switched-on market's
prices stop arriving while its market has been open for the whole allowed age (default 20 minutes), and
when the market, news, paper or agents worker has not sent a heartbeat for 10 minutes (an agents worker
busy with a run is exempt). Providers without a key are skipped. One alert per stall. The alert scans
for gold and for the other markets never run at the same time (a Redis lock).

## Claude judge

- The Overview and Gold pages show the latest verdict, its confidence, the model that answered and the calls used today.
- Ask for a verdict now (counts toward the daily cap): `POST /api/v1/judge/XAUUSD` with the `X-API-Key` header. The response has a `task_id`; poll `GET /api/v1/sync/result/{task_id}`.
- History: `GET /api/v1/judge/XAUUSD?limit=20`. Every verdict, skip and error is kept (the table is append-only).
- A verdict marked **Not judged** means the snapshot failed validation (for example stale data), so Claude was not called. **Judge failed** shows the reason: `auth_error` (wrong key), `rate_limited`, `refused`, `invalid verdict`, `unavailable`.
- The dashboard cannot trigger a verdict: the browser proxy is read-only, so page visits never spend API credit.

## AI analyst team

- **Model:** the analysts use `OLLAMA_DEFAULT_MODEL` (default `mistral-nemo:latest`). Install it on the host with `ollama pull mistral-nemo`. Ollama 0.5 or later is needed (structured outputs). The Model Management page shows whether the model is installed.
- **Schedule:** a full run (7 specialists, Risk Officer, Strategist, then one Claude verdict) every `ANALYSIS_INTERVAL_MINUTES` (60) while the market is open. Each run makes 9 local calls (more if a reply needs a correction) and 1 Claude call.
- **Run now:** `POST /api/v1/analysis/XAUUSD` with the `X-API-Key` header. Poll `GET /api/v1/sync/result/{task_id}`. In PowerShell:

  ```powershell
  $k = (Get-Content .env | Select-String '^API_KEY=').ToString().Split('=',2)[1]
  Invoke-RestMethod -Method Post -Headers @{'X-API-Key'=$k} http://localhost:8000/api/v1/analysis/XAUUSD
  ```

- **Check that the real models work (the Phase 3 and 4 exit test).** This runs the nine roles, the debate and the consensus on your real data without calling Claude:

  ```bash
  docker compose exec -e LIVE_OLLAMA_TESTS=1 backend pytest tests/live/test_live_ollama.py -v -s
  ```

- **Reading a report:**
  - **withdrawn** means the role produced no valid report. The card shows why: model not installed, Ollama unreachable, invalid output after one correction, or the time budget ran out.
  - **estimate** marks facts inferred from price alone (liquidity zones) or statistics from small samples.
- **Choosing models:**
  - Per role: `ROLE_MODELS={"technical":"local-llama3.1-8b"}`.
  - Fallbacks: `LLM_FALLBACK_MODELS=["local-llama3.1-8b"]`.
  - New models go in `backend/app/llm/models.yaml`, then rebuild the backend image.
  - A cloud model for an analyst needs both `approved: true` in the registry and `CLOUD_LLM_ENABLED=true`.
  - **OpenAI for the analysts** (registry id `openai`, model from `OPENAI_MODEL`, default `gpt-5-mini`):
    set `OPENAI_API_KEY`, `CLOUD_LLM_ENABLED=true`, `ANALYST_MODEL=openai` and `STRATEGIST_MODEL=openai`,
    then `docker compose up -d`. Each role's evidence is sent to OpenAI and billed to that key. To keep a
    local model as backup, add `LLM_FALLBACK_MODELS=["local-default"]`. For a non-reasoning model (for
    example `gpt-4.1-mini`), delete the `options` block of the `openai` entry in `app/llm/models.yaml`.
- **Slow machine:**
  - If runs hit `ANALYSIS_MAX_MINUTES` (90), raise it, raise `ANALYSIS_INTERVAL_MINUTES`, or use a smaller model.
  - `LLM_LOCAL_TIMEOUT_SECONDS` (600) limits one generation.
- **Usage:** `GET /api/v1/llm/usage?hours=24`, or the Model Management page. Every call is recorded, including failures and Claude's verdicts.

## Dashboard (Phase 5)

- **Overview:** the current decision, the last and next analyst run, today's spend, and data quality.
- **Gold Intelligence:** the chart shows a marker for each team decision and the latest proposed entry, stop
  and target (dashed = not approved). The data-quality panel says exactly what is stale or missing.
- **AI Analyst Team → Monitoring:** the positions grid (who said what in each run, and what the debate
  changed) and the run history (duration, decision, cost, and any failures or fallback models).
- **Why was the trade blocked?** The Consensus Centre lists every veto and no-trade reason; the data-quality
  reason names the inputs, e.g. `(candles_W1:stale)`.
- **Data-quality grades:** *blocking* (a required input: M15, H1, H4, D1 or the quote) means no analysis;
  *warning* (another input the analysts read: W1, macro data) blocks a trade unless
  `RISK_MIN_DATA_QUALITY=warning`; *notes* (M5 or M30 stale, no news) are shown but never block.
- **Before each run** the agent worker refreshes any stale required input. A scheduled run whose data is still
  stale is skipped with an `analysis.skipped` event (e.g. the provider is down) rather than recorded as NO TRADE.

## Paper trading (Phase 6)

- **What it does:** every minute the `paper-trading-worker` (task `hq.paper.tick`) turns new **approved**
  decisions into simulated orders, fills them on the next stored price, and closes positions at the stop,
  target, 72 h limit, or an opposite approved decision. It reads only the database; it calls no API and has
  no broker code.
- **Where to look:** Paper Trading (account, open position, every order and why any was refused, closed
  trades, assumptions); Performance Analytics (metrics, equity and drawdown); Overview ("Active paper
  positions"). API: `GET /api/v1/paper/account | positions | orders | performance`.
- **Settings** (`.env`, then restart the backend, scheduler and paper-trading-worker): `PAPER_STARTING_BALANCE`,
  `PAPER_SPREAD_USD`, `PAPER_SLIPPAGE_USD`, `PAPER_COMMISSION_PER_OZ`, `PAPER_SWAP_LONG_PER_OZ`,
  `PAPER_SWAP_SHORT_PER_OZ`, `PAPER_LATENCY_SECONDS`, `PAPER_TP_TRADE_THROUGH_USD`, `PAPER_ORDER_TTL_MINUTES`,
  `PAPER_SIGNAL_MAX_AGE_MINUTES`, `PAPER_MAX_HOLD_HOURS`, `PAPER_MAX_LEVERAGE`; risk per trade is
  `RISK_PER_TRADE_PCT`. `PAPER_TRADING_ENABLED=false` stops new orders and position management.
- **The starting balance is fixed** once the account exists (its row cannot be changed). History is never
  deleted; to start a fresh account, restore an earlier backup or ask for a reset tool.
- **Why no order?** The Paper Trading page lists every refused or expired order with its reason. If there
  are no orders at all, no decision has been approved (see the Consensus Centre).

## Prediction accuracy (Phase 7)

- Every judgement (Claude, the team's proposal, each analyst) states a horizon: 4 hours, 1 day, 3 days or
  1 week. Every 5 minutes the paper worker (`hq.predictions.score`) checks those whose horizon has ended
  against the stored price. Where to look: Performance Analytics → Prediction accuracy;
  `GET /api/v1/predictions/XAUUSD/accuracy`.
- A move smaller than half the average hourly range of the previous day counts as no move.
- Settings: `PREDICTION_SCORING_ENABLED`, `PREDICTION_MIN_OUTCOMES` (checked views an analyst needs before its
  record changes its vote weight; default 20), `PREDICTION_SETTLE_MINUTES`, `PREDICTION_WAIT_HOURS`.
- "Not checked: no price stored near …" means the price history has a gap there (the PC was off or asleep).

## Backtesting (Phase 7)

Open **Backtesting** (Trading section).

1. **Load more history** once. It fetches up to 5000 H4 and H1 bars of XAUUSD (2 API credits); the
   regular sync only keeps about 1000 bars per timeframe. A successful load can be repeated after 6 hours.
2. **Rules**: choose the period (from "earliest backtest start" in the Stored history panel), a signal and
   any settings to try, then **Run backtest**. It usually takes under a minute on the paper worker.
3. **Decision replay**: choose a period with stored team decisions and the settings to try. The page lists
   which decisions would have been different and compares the trades.

Settings changed here apply to that run only; the live system keeps the values on the Settings page.
Every run is stored and cannot be edited or deleted. A rules backtest uses a mechanical signal, not the AI
team; read the notes shown with each result.

## Settings page

- **Settings** in the sidebar. Risk limits, consensus thresholds, paper-trading costs and cost controls can be
  changed there within fixed bounds; they apply from the next run or paper tick (no restart). "Reset" returns
  to the `.env` value. Every change is listed under "Change history" (table `settings_changes`).
- Everything else (trading mode, keys, providers, models, schedules) is shown read-only and changed in `.env`
  followed by `docker compose up -d`.
- API: `GET /api/v1/settings`, `PUT /api/v1/settings/{key}` with `{"value": ...}` or `{"reset": true}`.

## Alerts

- Every minute the paper worker (`hq.alerts.scan`) runs the alert rules over stored data (no API calls) and
  stores each new event once. Where to look: the bell at the top right (unread count, latest 8) and the
  **Alerts** page (history, rule switches and thresholds, delivery channels). API: `GET /api/v1/alerts`,
  `GET /api/v1/alerts/rules`, `PUT /api/v1/alerts/rules/{rule}`, `POST /api/v1/alerts/read`.
- Rules (all on by default): major economic announcements (before and at release), breaking news on chosen
  topics (keyword tags, default geopolitics), XAUUSD moves (default 0.5% within 60 min), market structure
  changes (default H4 and D1), consensus changes, high analyst disagreement (default 0.6), Claude's current
  call invalidated (a 5-minute close beyond the price in its invalidation, else the plan's stop), and paper
  entries, exits and refused orders.
- A rule only looks back 6 hours, so turning one on does not flood the bell with old events.
- `ALERTS_ENABLED=false` stops the scan (the page says so). Email is not built.
- **Telegram:** create a bot with @BotFather and put its token in `.env` as `TELEGRAM_BOT_TOKEN`, then
  `docker compose up -d`. On the Alerts page: send the bot a message, press "Find my chat", choose the chat,
  "Send test message", and switch Telegram on. Choose there which severities and rules are sent. Every send
  is recorded in `alert_deliveries` (status, attempts, Telegram's error). Failures retry for up to 6 hours;
  "bot was blocked" or "chat not found" stop at once and show as "Last problem" on the panel. To stop
  messages, switch Telegram off (waiting messages are dropped) or remove the token. If the token leaks,
  revoke it in @BotFather (`/revoke`) and put the new one in `.env`.
- The browser proxy forwards only these alert writes, all from the dashboard's own origin: rule settings,
  "mark all read", and the Telegram settings, test message and chat lookup.

## Debate and consensus

- **What a run does now:** 7 specialists → Risk Officer → Chief Strategist → (if they disagree) debate rounds →
  reassessment → weighted vote → Claude's verdict → no-trade rules and risk review → the decision.
- **Cost:** a run with a debate makes roughly 9 + 3-8 per round + 2-7 reassessment calls, plus 1 Claude call.
  On `gpt-5-mini` that is a few cents. `DEBATE_MAX_ROUNDS` and `DEBATE_TOKEN_BUDGET` cap the debate (the reassessment always runs, one call per
  analyst who took part); `DEBATE_ENABLED=false`
  turns the debate off (the vote then uses the original reports).
- **Reading the decision** (Consensus Centre):
  - **NO TRADE** with "No trade:" reasons: a rule fired whatever the vote (data quality, too few votes,
    too much disagreement, critical news during the run, stale data at decision time).
  - **NO TRADE** with "Veto:" reasons: a BUY or SELL was proposed and the risk review refused it
    (reward:risk, event blackout, extreme volatility, or the Risk Officer rated it unacceptable). The
    proposal is kept for the record; the database will not store it as approved.
  - **approved**: a paper-trading opportunity that passed every rule. The paper account trades only these.
- **Check a decision:** `GET /api/v1/consensus/verify/{id}` recomputes it from the stored inputs and reports any
  difference. The Consensus Centre runs this check for the latest decision.
- **History:** `GET /api/v1/consensus/XAUUSD/history` lists recent decisions and marks where the decision changed.

## Ollama

Ollama runs natively on the host, outside Docker, on every OS. Containers reach it at `http://host.docker.internal:11434`, which Docker Desktop provides on macOS and Windows; Compose adds it on Linux.

```bash
./scripts/check_ollama.sh
```

```powershell
powershell -ExecutionPolicy Bypass -File scripts\check_ollama.ps1
```

Both scripts check from the host and from inside the backend container.

### Memory and GPU sizing

| Machine | Guidance |
|---|---|
| Apple Silicon, 24 GB unified memory | Docker Desktop VM and models share one pool. Give Docker ~6 GB. 8B Q4 models (~5 GB) are comfortable; one 14B Q4 (~9 GB) at a time is the ceiling. |
| Windows/Linux with NVIDIA GPU | Ollama uses the GPU automatically. Model size is limited by VRAM (8 GB VRAM ≈ 8B Q4; 12–16 GB ≈ 14B Q4). |
| Windows with WSL 2, no GPU | CPU inference is slow. Cap WSL memory in `%UserProfile%\.wslconfig` (e.g. `memory=6GB`) so Ollama keeps the rest. Prefer 3–8B models. |

Keep `AGENT_CONCURRENCY=1` unless you have spare memory for two models at once. The stack itself uses about 1.5 GB at idle.

If the backend reports Ollama as unreachable:

1. Check that Ollama is running: run `ollama serve`, or start the Ollama app.
2. On the host, run `curl localhost:11434/api/version`. In PowerShell, use `Invoke-RestMethod http://localhost:11434/api/version`.
3. Windows only: allow port 11434 through Windows Defender Firewall for private networks.

## Backups

macOS / Linux:
```bash
./scripts/backup.sh
```
```bash
./scripts/restore.sh backups/hq_20261203T092447Z.dump
```

Windows:
```powershell
powershell -ExecutionPolicy Bypass -File scripts\backup.ps1
```
```powershell
powershell -ExecutionPolicy Bypass -File scripts\restore.ps1 backups\hq_20261203T092447Z.dump
```

How backup and restore work:

- Backups are written to `./backups` as PostgreSQL custom-format dumps. The newest 14 are kept.
- `pg_dump` prints warnings about circular foreign keys on TimescaleDB catalog tables. These are expected.
- Restore asks for confirmation and stops the app services while it runs. It wraps `pg_restore` in `timescaledb_pre_restore()` / `timescaledb_post_restore()`, as TimescaleDB requires.
- Schedule daily backups with `cron` or `launchd` on macOS/Linux, or Task Scheduler on Windows. Copy `./backups` to another machine.

## Security notes

- Published ports bind to `127.0.0.1` only.
- Every `/api/v1` route needs `X-API-Key`. If `API_KEY` is unset, the API fails closed and returns 503.
- The browser talks only to the frontend's proxy (`/api/hq/...`). It forwards GET for an allowlist of read paths, and POST/PUT only for an allowlist of the dashboard's own settings and actions (alert rules, Telegram, settings, backtests, switching markets and starting their analysis), only from the same origin, at most 10 writes a minute per path and 60 in all (then HTTP 429).
- The MT5 bridge listens on 127.0.0.1 by default, needs `MT5_BRIDGE_TOKEN` on every request, answers GET only and has no trading calls (a test checks the file).
- `python3 scripts/check_secrets.py` fails if a tracked file looks like it holds a key or token, or if `.env` is tracked. It runs in CI on every push.
- Dependency audits (`pip-audit`, `npm audit`): 0 known vulnerabilities on 2026-12-05.

## Continuous integration

`.github/workflows/ci.yml` runs on every push and pull request: the secret scan, the bridge tests, the
whole stack built with Docker Compose, backend lint and tests (unit and integration), the frontend type
check and audit, and the browser tests. It uses throwaway secrets and no provider keys. Results appear on
the repository's Actions tab on GitHub.

## Storage and memory

- Quotes are compressed after 14 days and deleted after 180 days (TimescaleDB policies, migration 0015).
  Bars and every decision, report, trade and alert are kept.
- Each service has a memory ceiling (`mem_limit` in `docker-compose.yml`, from 384 MB to 2 GB, well above
  normal use). A service that exceeds it is stopped by Docker and restarted.
- Day-to-day checks and fixes: [RUNBOOK.md](RUNBOOK.md).
- Provider keys are used only inside backend containers.
- News text is treated as untrusted. Markup and control characters are stripped, and the text is never used as instructions.

## Building behind a TLS-intercepting proxy

Both Dockerfiles accept an optional BuildKit secret, `extra_ca`, holding a CA bundle:

```bash
docker build --secret id=extra_ca,src=/path/to/ca.pem -t trading-hq-backend:local backend
```
