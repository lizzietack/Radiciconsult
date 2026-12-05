# AI Trading Intelligence HQ — System Architecture

Status: design baseline for all phases. Phase 1 implements only the foundation
(see `DEVELOPMENT_STATUS.md`). Everything below Phase 1 is a *design*, not a
claim of working functionality.

Operating mode for the initial release: **RESEARCH + PAPER TRADING ONLY.**
There is no broker execution code in this repository, and the backend refuses
to start with any other mode.

---

## 1. Environment inspection

| Item | Supported targets | Build/test sandbox (this repo's dev container) |
|---|---|---|
| OS | macOS (Apple Silicon, 24 GB reference machine), Windows 10/11, Linux | Linux x86_64, 4 vCPU, 15 GB RAM |
| Containers | Docker Desktop (macOS; Windows with WSL 2) or Docker Engine + Compose | Docker Engine 29 + Compose v5 |
| Local LLM | Ollama native on the host, `host.docker.internal:11434` | Native Ollama download is blocked by the sandbox network; the `ollama/ollama` image is used as a stand-in exposed on the host port. Model weights (registry.ollama.ai) are not reachable, so no inference test is possible here. |
| Scripts | `scripts/*.sh` (macOS/Linux), `scripts\*.ps1` (Windows) | Both tested; `.ps1` under PowerShell 7.4 in a container |
| Python | 3.12 in containers | 3.13 host, 3.12 in containers |
| Node | 22 in containers | 22 |

Consequence: connectivity, health and fallback paths can be tested here; real
model inference and real market data must be verified on the user's Mac with
real credentials.

---

## 2. System architecture

```
                        ┌─────────────────────────── macOS host ───────────────────────────┐
                        │  Ollama (native, Metal)  :11434                                   │
                        └──────────────▲────────────────────────────────────────────────────┘
                                       │ host.docker.internal:11434
┌──────────── Docker Compose network ──┼──────────────────────────────────────────────────────┐
│                                      │                                                      │
│  frontend (Next.js) ──HTTP/WS──► backend (FastAPI) ──► postgres (Timescale)                 │
│   server-side proxy holds API key      │   │                  ▲                             │
│                                        │   └──► redis ◄───────┼───────────┐                 │
│                                        │   (broker, cache, pub/sub)       │                 │
│                                        ▼                      │           │                 │
│   scheduler (celery beat) ──► queues: agents | market | news | paper                         │
│                                        │                                                     │
│   agent-orchestrator  (Celery, queue=agents, concurrency=1, LangGraph, model router)        │
│   market-data-worker  (Celery, queue=market, provider adapters, validation)                 │
│   news-worker         (Celery, queue=news, feeds, calendar, dedupe)                         │
│   paper-trading-worker(Celery, queue=paper, fill simulator, P&L marking)                    │
└──────────────────────────────────────────────────────────────────────────────────────────────┘
        external: market data APIs, news APIs, optional cloud LLM APIs (all via adapters)
```

Principles

* **One backend codebase, several process roles.** `backend/` is a single Python
  package; each Compose service runs it with a different entrypoint/queue. This
  keeps schemas and adapters shared while preserving service boundaries
  (communication only via HTTP API, Redis queues/pub-sub and the database).
* **API is the only write path from the UI.** Frontend never talks to Postgres,
  Redis, Ollama or cloud LLMs directly, and never holds provider keys.
* **Untrusted input isolation.** News/market text is passed to agents only as
  quoted data inside a fixed envelope; agent policy, routing and configuration
  are never read from model output or external content.
* **Append-only audit.** Analyses, reports and votes are insert-only; revisions
  are new rows linked to the original.
* **UTC storage**, Africa/Accra rendering in the dashboard.

---

## 3. Repository structure

```
.
├── docker-compose.yml          # all services
├── .env.example                # every configurable value, no secrets
├── DEVELOPMENT_STATUS.md       # phase-by-phase truthful status
├── docs/
│   ├── ARCHITECTURE.md         # this file
│   ├── API_SUBSCRIPTIONS.md    # providers, what each offers, costs/licensing notes
│   └── OPERATIONS.md           # startup, backup/restore, troubleshooting
├── scripts/                    # start.sh, backup.sh, restore.sh, check_ollama.sh
├── backend/
│   ├── Dockerfile
│   ├── pyproject.toml
│   ├── alembic.ini
│   ├── alembic/versions/       # migrations
│   ├── app/
│   │   ├── main.py             # FastAPI app factory
│   │   ├── core/               # config, logging, security, safety mode
│   │   ├── db/                 # engine/session, declarative base
│   │   ├── models/             # SQLAlchemy ORM
│   │   ├── schemas/            # Pydantic API + agent I/O schemas
│   │   ├── api/routes/         # HTTP + WebSocket routes
│   │   ├── llm/                # model registry, provider adapters, router   (P1 Ollama client; P3 router)
│   │   ├── data/               # market/news provider adapters + validation  (P2)
│   │   ├── agents/             # nine roles, prompts, LangGraph graph        (P3–P4)
│   │   ├── consensus/          # voting maths, risk veto                     (P4)
│   │   ├── paper/              # execution simulator, accounting             (P6)
│   │   ├── alerts/             # alert rules + channel adapters              (P5+)
│   │   └── workers/            # Celery app, task modules per queue
│   └── tests/
└── frontend/
    ├── Dockerfile
    ├── package.json
    ├── app/                    # Next.js App Router pages (12 nav sections)
    ├── components/
    ├── lib/                    # server-side backend client, time formatting
    └── e2e/                    # Playwright tests
```

---

## 4. External dependencies

Runtime (backend): FastAPI, Uvicorn, Pydantic v2 + pydantic-settings,
SQLAlchemy 2, Alembic, psycopg 3, Celery 5, redis-py, httpx. From Phase 3:
LangGraph, langchain-core (message types only). From Phase 2: pandas/numpy for
indicators (no TA-Lib binary dependency).

Runtime (frontend): Next.js 15, React 19, TypeScript, Tailwind CSS,
`lightweight-charts` (Phase 5).

Infrastructure: `timescale/timescaledb:2.17.2-pg16`, `redis:7.4-alpine`,
`python:3.12-slim`, `node:22-alpine`.

Dev/test: pytest, pytest-asyncio, ruff, pip-audit; Playwright for E2E;
`npm audit` for frontend dependencies.

---

## 5. Required API subscriptions (summary — detail in `docs/API_SUBSCRIPTIONS.md`)

None is required for Phase 1. From Phase 2 at least one XAUUSD source is
required. **No provider is assumed to offer licensed real-time spot XAUUSD.**

| Need | Candidate providers (adapters planned) | Notes |
|---|---|---|
| XAUUSD spot/intraday OHLC | **Twelve Data (default, free plan works)**, OANDA v20 (needs a v20 API token, not an MT4/MT5 login), Polygon.io (currencies), broker MT5 bridge (later) | OANDA practice data is indicative, not exchange-licensed. Check each provider's redistribution terms. |
| DXY / yields / real yields | FRED (free key: DGS10, DFII10, T10YIE), Twelve Data/Polygon for intraday DXY | FRED is daily; intraday DXY requires a paid feed. |
| Crypto | Exchange public REST/WS (e.g. Binance, Coinbase) | Public market data, check ToS per region. |
| Economic calendar | Trading Economics (paid), Finnhub (free tier), FRED release calendar | Calendar must carry actual/forecast/previous with timestamps. |
| News | Finnhub, Marketaux, NewsAPI, official RSS (Fed, ECB, BLS, BEA) | Every item stores URL + publication time; no scraping beyond provider ToS. |
| Cloud LLM (optional) | Any OpenAI-compatible endpoint; additional adapters as needed | Off by default; provider must be explicitly approved in config. |

---

## 6. Database schema (PostgreSQL + TimescaleDB)

All timestamps are `timestamptz` in UTC. `id` columns are UUID unless noted.
Tables marked *(immutable)* are insert-only, enforced by a trigger that rejects
`UPDATE`/`DELETE` (added with the table's migration).

**Phase 1 (implemented)**
* `system_events` — id, occurred_at, level, source, event_type, message, payload jsonb.
* `app_settings` — key (pk), value jsonb, updated_at. Non-secret runtime settings.

**Phase 2 — market intelligence (implemented in migration 0002; also `macro_observations`: series_id, obs_date, provider, value, realtime_start, retrieved_at — FRED data with vintage)**
* `instruments` — symbol pk (`XAUUSD`, `EURUSD`, `BTCUSD`, `DXY`, `US10Y`…), asset_class, display_name, pip_size, contract_size, quote_ccy.
* `candles` *(hypertable on ts)* — instrument, timeframe (`M5…W1`), ts, open, high, low, close, volume nullable, provider, retrieved_at, validation_status; unique (instrument, timeframe, ts, provider).
* `quotes` *(hypertable)* — instrument, ts, bid, ask, mid, provider, retrieved_at.
* `market_snapshots` *(immutable)* — id, instrument, created_at, payload jsonb (candles refs, indicators, intermarket values), data_quality jsonb (freshness per input, gaps, discrepancies), validation_status.
* `news_items` — id, provider, source, url, title, summary, published_at, retrieved_at, instruments text[], importance, content_hash (unique, dedupe), validation_status.
* `economic_events` — id, provider, country, name, scheduled_at, importance, actual, forecast, previous, unit, retrieved_at; unique (provider, name, scheduled_at).

**Phase 3–4 — analysis, debate, consensus** *(all immutable)*
* `analysis_runs` — id, instrument, horizon, snapshot_id, started_at, finished_at, status, graph_version, config jsonb (weights, limits), token_budget, tokens_used.
* `analyst_reports` — id, run_id, role, stage (`original|revised`), parent_report_id, model_id, bias (`bullish|bearish|neutral|withdrawn`), confidence, timeframe, supporting_evidence jsonb, opposing_evidence jsonb, evidence_ids text[], levels jsonb, expected_conditions, invalidation, data_sources jsonb, created_at.
* `debate_messages` — id, run_id, round, speaker_role, target_role, claim, evidence_ids text[], created_at.
* `votes` — id, run_id, role, report_id, direction, raw_confidence, weight_components jsonb (accuracy, calibration, evidence, freshness, timeframe), final_weight.
* `consensus_reports` — id, run_id, decision (`STRONG_BUY…STRONG_SELL|NO_TRADE`), bullish_pct, bearish_pct, neutral_pct, weighted_score, disagreement, risk_status, veto_reasons jsonb, trade_plan jsonb, reasoning jsonb, created_at.
* `prediction_outcomes` — id, report_id or consensus_id, evaluated_at, horizon_end, realised_return, hit bool, brier_component. (Outcomes are new rows; predictions are never modified.)
* `analyst_reliability` — role, instrument, timeframe, window, n, directional_accuracy, brier, updated_at (derived, recomputable).

**Phase 3 — model routing**
* `model_registry` — id, name, provider (`ollama|openai_compatible|…`), model, base_url, approved bool, local bool, ctx_window, est_ram_gb, cost_in_per_mtok, cost_out_per_mtok, enabled.
* `role_model_assignments` — role, primary_model_id, fallback_model_ids uuid[].
* `model_usage` *(immutable)* — id, run_id, role, model_id, provider, tokens_in, tokens_out, latency_ms, est_cost_usd, outcome (`ok|error|timeout|fallback`), created_at.

**Phase 6 — paper trading (as built, migration 0008)**
* `paper_accounts` *(append-only)* — id, name, starting_balance, currency, assumptions, created_at.
* `paper_orders` — id, account_id, consensus_id (one open order per decision), position_id, purpose `open|close`, side, status `pending|filled|cancelled|rejected`, reason, requested_at, plan, qty, filled_at, fill_price, fill_mid, spread_cost, slippage, price_source. Frozen once not pending.
* `paper_positions` — id, account_id, entry_order_id, consensus_id, side, qty, entry_price/mid, stop, target, planned_rr, rr_at_fill, risk_usd, opened_at, max_hold_until, status `open|closed` (one open per instrument), closed_at, exit_price/mid, exit_reason, gross_pnl, execution_cost, commission, swap, net_pnl, r_multiple, assumptions. Frozen once closed.
* The equity curve and drawdown are computed from closed positions on request (no separate table). Entry, exit and refusal events go to `system_events`.

**Phase 7 — prediction accountability (as built, migration 0009)**
* `prediction_outcomes` *(append-only, one per judgement)* — kind `judge|team|analyst`, source_id, run_id, role, stage, direction, confidence, horizon `4h|1d|3d|1w`, horizon_label, made_at, check_at, status `scored|unscorable`, reason, ref_price, outcome_price, move, band, realized `up|down|flat`, correct, approved, plan_side, stop, target, path_hit, scored_at.

**Alerts (as built, migration 0010)**
* `alerts` *(append-only)* — id, created_at, occurred_at, rule, severity `info|warning|critical`, instrument, title, body, link, dedupe_key (unique: one alert per event), payload. There is no acknowledged_at column: "read" is one bookmark time in `app_settings` (`alerts.read_through`), so the history is never edited. Rule settings are in `app_settings` (`alerts.rules`); the last seen market structure per timeframe in `alerts.structure_state`.
* Delivery (`app/alerts/channels.py`): the dashboard reads the stored alerts; Telegram (`app/alerts/telegram.py`, Bot API `sendMessage`) is sent from the alert scan on the paper worker.
* `alert_deliveries` *(migration 0013)* — id, alert_id, channel, status `pending|sent|failed|gave_up`, attempts, last_error, created_at, last_attempt_at, next_attempt_at, sent_at, message_id; unique (alert_id, channel). A trigger refuses deletes and any change once `sent` or `gave_up`. The Telegram chat and filters are in `app_settings` (`alerts.channels`), the last test in `alerts.telegram_test`; the bot token is only in the environment (`TELEGRAM_BOT_TOKEN`) and is redacted from logs.

**Settings (as built, migration 0011)**
* `settings_changes` *(append-only)* — id, changed_at, key, old_value, new_value, action `set|reset`, source. Current overrides of the dashboard-editable settings are in `app_settings` (`settings.overrides`); the `.env` value is the default. Each process applies them before every task and API request (`app/core/runtime.py`).
* `backtest_runs` — id, created_at, kind `rules|replay`, status `queued|running|done|failed`, params (every value used, including costs), result, error, started_at, finished_at. A trigger refuses deletes, changes to the parameters, and any change once a run is `done` or `failed`. Code in `app/backtest/` (engine, replay, service); the job `hq.backtest.run` runs on the paper worker and reads only stored data. Loading more history is the market-worker job `hq.market.load_history`.

**Cross-cutting**: `audit_log` *(immutable)* (actor, action, resource, ts, payload): not built.

---

## 7. Agent interfaces

Every analyst is a pure function over a validated snapshot:

```python
class AnalystInput(BaseModel):
    run_id: UUID
    role: Role
    instrument: str
    horizon: Literal["intraday", "short", "medium", "long"]
    snapshot: MarketSnapshotView      # only the slices relevant to the role
    untrusted_documents: list[QuotedDocument]   # news text, wrapped & labelled as data
    prior_reports: list[AnalystReport] = []     # EMPTY in the independent stage

class Evidence(BaseModel):
    id: str               # stable hash of (source, datum) — used for de-duplication in voting
    kind: Literal["price", "indicator", "macro", "news", "positioning", "statistic", "inference"]
    statement: str
    source: str           # provider + record id / URL
    observed_at: datetime
    is_estimate: bool     # e.g. inferred liquidity, hypotheses

class AnalystReport(BaseModel):
    role: Role
    instrument: str
    timeframe: str
    bias: Literal["bullish", "bearish", "neutral", "withdrawn"]
    confidence: confloat(ge=0, le=1)     # self-reported, NOT a win probability
    supporting_evidence: list[Evidence]
    opposing_evidence: list[Evidence]
    key_levels: list[PriceLevel]
    expected_conditions: str
    invalidation: str
    data_sources: list[str]
```

LLM outputs are parsed into these schemas; on parse failure the agent gets one
repair attempt, then the report is recorded as `withdrawn` with the error.
Evidence ids referenced by an agent must exist in the snapshot or in its own
tool results — fabricated ids are rejected.

Deterministic computation (indicators, statistics, position sizing, R:R,
correlations) is done in Python and handed to the LLM as facts; LLMs interpret,
they do not calculate. The Risk Officer's veto is rule-based code; the LLM only
writes the narrative.

---

## 8. LangGraph workflow

```
collect_data → validate_data ──(invalid/stale)──► abort_no_trade
                     │
                     ▼
         fan_out_independent_analysis   (8 analysts; sequential or bounded-parallel
                     │                  per resource scheduler; no shared context)
                     ▼
            collect_reports → strategist_identify_disagreements
                     │              │
                     │      (disagreement > θ and rounds < max and tokens < budget)
                     │              ▼
                     │        debate_round ──► loop
                     ▼
               reassessment  (each analyst: maintain | revise | withdraw; originals kept)
                     ▼
               weighted_vote (deterministic; kept as a reference and cross-check)
                     ▼
               claude_judge  (final direction; reads snapshot + reports + debate + vote)
                     ▼
               risk_review   (deterministic rules + narrative) ──veto──► decision=NO_TRADE/WAIT
                     ▼
               strategist_final_report → persist (immutable) → publish (Redis → WS)
```

State object: run metadata, snapshot id, `reports_original`, `debate_log`,
`reports_revised`, `votes`, `risk_assessment`, `decision`, `budget` (tokens,
rounds), `errors`. Each node persists its output before transitioning, so a
crashed run is resumable/auditable. A breaking-news event of configured
importance during a run sets `invalidated_by_news` and forces the strategist to
re-collect data or conclude NO_TRADE.

### 8a. Claude as the final judge (decided 2026-12-03 at the user's request)

The final direction is decided by Claude through the Anthropic API, not by the vote alone.

* **Inputs:** the validated market snapshot (quote, H1/H4/D1/W1 candles, FRED macro, high-impact
  events, headlines, data-quality report) and, from Phase 3, every analyst report, the debate log and
  the weighted vote. Headlines are delimited and marked as third-party text the judge must not obey.
* **Output:** a structured verdict enforced by the API's JSON-schema output: direction
  (BULLISH / BEARISH / NEUTRAL / NO_TRADE), confidence 0-100, horizon, summary, key drivers, risks,
  the invalidation level, and data concerns. It is validated again on receipt and stored append-only
  in `judge_verdicts` with the model that served it, token usage and the request id.
* **Gates around it:**
  - A rejected snapshot never reaches Claude; NO_TRADE is recorded instead.
  - A refusal, truncated reply, invalid output or API failure is recorded as an error with
    direction NO_TRADE. Nothing is guessed.
  - A daily call cap (default 24) and a schedule that pauses while the market is closed bound cost.
  - The Risk Officer's veto still applies after the judge (Phase 4). The judge never places orders.
* **Model:** `claude-opus-5-5` at effort `high` by default (configurable). Server-side refusal
  fallback (`fallbacks: "default"`) is on, so a safety decline is retried on Anthropic's default
  fallback model; the stored `served_model` shows which model answered.
* **Until Phase 3 exists** the judge rules on the snapshot directly, and says so in its prompt.
* **Data leaving the machine:** each verdict sends the snapshot to Anthropic. Credentials, the
  database and paper positions are never sent.

---

### 8b. Phase 3 run as built (2026-12-03)

Phase 3 ran a fixed sequence; Phase 4 wraps these same steps in the LangGraph workflow (8c).

```
snapshot.build → (rejected → run aborted, judge records NO_TRADE without an API call)
  → evidence.build (deterministic facts with stable ids; stored on the run)
  → 7 specialists, sequential, each seeing only its evidence groups (no other reports)
  → Risk Officer (risk-engine numbers + the specialists' summaries; bias fixed neutral)
  → Strategist (all eight reports + a vote count computed in code)
  → Claude judge (snapshot + all reports with the cited facts' statements + the risk engine)
```

* Evidence ids are restricted by the output schema and checked again on receipt. Stored statements come
  from the catalogue. One correction attempt is allowed; after that the role is `withdrawn`.
* The Risk Officer's numbers and veto conditions are computed in Python (`evidence._risk`). The veto is
  reported in Phase 3 and enforced on trade proposals in Phase 4.
* Default models: every role → `local-default` (= `OLLAMA_DEFAULT_MODEL`, `mistral-nemo:latest`), chosen
  by the user on 2026-12-03 ("local analysts, Claude as final judge").
* Deviation: the registry is `backend/app/llm/models.yaml`, and role assignments come from `.env`
  rather than the `model_registry` / `role_model_assignments` tables. `model_usage` is a table as designed.

---

### 8c. Phase 4 workflow as built (2026-12-03)

`app/agents/graph.py` is a LangGraph `StateGraph`:

```
prepare ──(snapshot rejected)──► abort (NO_TRADE consensus stored, judge records NO_TRADE) ──► END
   │
analyse (7 specialists) → risk_officer → strategist
   │
   ├─(disagreement)─► debate ──(open challenges, rounds and token budget left)──► debate
   │                    │
   │                 reassess (maintain | revise | withdraw; new stage="revised" rows)
   │                    │
   └─(none)─────────────┴──► vote (code) → judge (Claude) → decide (gates + risk review) → END
```

* **Debate trigger:** the Strategist named a disagreement between analysts with valid reports, or the tally
  is split (bullish and bearish both present). Round 1: those analysts plus the Risk Officer. Each later
  round: the analysts challenged in the round before. It ends when no challenge is open, at
  `DEBATE_MAX_ROUNDS`, at `DEBATE_TOKEN_BUDGET` (checked before each turn), or at the run's time budget; the
  reason is stored. The budget covers the debate only: the reassessment is not cut by it, so a long debate
  cannot leave the analysts who took part without a chance to reassess.
* **Messages** (`debate_messages`, append-only): speaker, target, stance (challenge, rebuttal, concession,
  support), claim, and at least one evidence id. The ids are restricted by the schema to the speaker's
  evidence plus everything any analyst cited, and checked again on receipt.
* **Reassessment:** each specialist who spoke or was challenged reads the whole debate and writes a full
  report with a decision. "maintain" must keep the original bias. Originals are never changed. If a
  reassessment fails, the original stands and the failure is recorded on the run.
* **Claude** receives the original and revised reports, the debate transcript (with the cited facts'
  statements) and the weighted vote.
* **Not built yet:** resuming a crashed run from its last node (each node commits its output, so the trail
  is auditable, but a restarted run starts again), and calibration from outcomes (Phase 7).

---

## 9. Consensus mathematics (as built, `app/consensus/`)

For specialist *i* with direction dᵢ ∈ {+1, 0, −1} and confidence cᵢ ∈ [0, 1] (the Risk Officer and the
Strategist do not vote):

```
wᵢ = accuracyᵢ^a · calibrationᵢ^b · evidenceᵢ^c · freshnessᵢ^d · timeframeᵢ^e    (exponents: CONSENSUS_WEIGHT_EXPONENTS)
score = Σ wᵢ·dᵢ·cᵢ / Σ wᵢ          bullish/bearish/neutral % = share of Σ wᵢ
disagreement = weighted standard deviation of dᵢ (0 = unanimous, 1 = evenly split bull/bear)
```

* **accuracy** = (1 + hits) / (2 + n), a Beta(1,1) prior: 0.5 for everyone until Phase 7 records
  outcomes. **calibration** = 1.0 until then. Both are stored with n so the prior is visible.
* **evidence**: each supporting fact counts 1/k when k voting analysts cite it (one datum cannot confirm a
  direction k times); estimated facts count 0.6; citing opposing facts adds 0.5; divided by
  `CONSENSUS_EVIDENCE_TARGET` (3) and clipped to [0.1, 1].
* **freshness** = 1 − 0.5 × the share of cited facts whose snapshot input was flagged stale or missing.
* **timeframe**: `CONSENSUS_TIMEFRAME_RELEVANCE` for the 1-3 day decision (H1 0.6, H4 1.0, D1 1.0, W1 0.7).
* **Vote grade:** |score| ≥ 0.6 STRONG, ≥ 0.25 BUY/SELL, else NEUTRAL_WAIT; no valid votes = NO_TRADE.
* **Decision** (`decision.decide`): Claude's direction, graded by the vote. STRONG needs the vote past the
  strong threshold and Claude at ≥ 70%. A vote leaning the other way beyond 0.25 turns it into NO_TRADE.
  Without a verdict, the vote's grade is used and the reasoning says so.
* **No-trade gates**, whatever the vote: snapshot quality below `RISK_MIN_DATA_QUALITY`, fewer than
  `CONSENSUS_MIN_VOTERS` valid votes, disagreement above `CONSENSUS_MAX_DISAGREEMENT`, news of relevance ≥
  `CRITICAL_NEWS_MIN_RELEVANCE` or a high-impact release arriving during the run, or the quote going stale
  by decision time.
* **Risk review** of a BUY/SELL: that side's reward:risk ≥ `RISK_MIN_RR`, no high-impact event inside the
  blackout, H4 volatility below the 95th percentile, and (if `RISK_OFFICER_CAN_VETO`) the Risk Officer did
  not rate it unacceptable. A veto makes the decision NO_TRADE. Database checks on `consensus_reports`
  refuse any row that carries a veto reason and is not NO_TRADE, and any approval without a trade plan,
  a directional decision and empty veto and no-trade lists.
* **Reproducible:** every input (ballots, config, judge verdict, risk numbers, gate context) is stored in
  `consensus_reports.inputs`; `GET /consensus/verify/{id}` recomputes and compares. Votes are stored in
  `votes` with every component.

---

## 10. Model routing

* `model_registry` is the YAML file `MODEL_REGISTRY_FILE` (default `backend/app/llm/models.yaml`); see 8b. Providers are
  adapters implementing `chat(messages, schema, max_tokens) -> Result`.
* Task classes: `routine_report`, `extraction`, `debate`, `arbitration`.
  Default: local for the first two, cloud (if configured *and approved*) for the
  last two, else local. The final judgement is always Claude (section 8a).
* Per-role manual override via `role_model_assignments`.
* Fallback chain only within the approved set; an unapproved provider is never
  used, and every fallback is logged to `model_usage` and surfaced in the UI.
* Resource scheduler: a Redis semaphore `llm:local:slots` (default 1) and a
  "loaded model" key; jobs needing a different local model wait until the
  current batch finishes, avoiding two large models resident at once on 24 GB.
  Ollama `keep_alive` is set per request.
* Local-only mode: when cloud is unreachable or `CLOUD_LLM_ENABLED=false`, tasks
  route locally and the UI lists capabilities that are degraded.

---

## 11. Phased implementation plan

| Phase | Scope | Exit test |
|---|---|---|
| 1 Foundation | Repo, Compose (9 services), FastAPI, Alembic, Postgres/Timescale, Redis, Celery queues, Ollama connectivity, Next.js shell with 12 sections, API-key auth, paper-only guard, JSON logs, backup scripts | `docker compose up` healthy; backend tests; Ollama reachable/unreachable both reported correctly |
| 2 Market intelligence | Instruments, provider adapters (OANDA/Twelve Data/FRED/Finnhub), candles M5–W1, calendar, news with dedupe, validation | Real provider fetch with user key; stale/duplicate/gap tests |
| 3 Analyst team | Nine roles, schemas, registry, router, usage tracking | Each role returns a valid report from a real local model |
| 4 Debate & consensus | LangGraph graph, debate, reassessment, voting, veto | Scenario tests (all bull/bear, split, veto, stale data, model down) |
| 5 Gold dashboard | Charts, gold intel, analysts, debate room, consensus, WS | Playwright E2E against real backend |
| 6 Paper trading | Account, simulator (spread, slippage, latency, gaps, partials, swap), metrics | Gap-through-stop and fill-realism tests |
| 7 Intelligence improvement | Outcome evaluation, calibration, backtests | Recomputed weights reproducible |
| 8 Hardening | Rate limits, dependency audit, perf, docs | Security checklist |
