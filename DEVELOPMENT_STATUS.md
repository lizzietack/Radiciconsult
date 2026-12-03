# Development status

Last updated: 2026-12-03 (UTC)

| Phase | Status |
|---|---|
| 1 Foundation | **Done.** Tested in a Linux Docker sandbox; still needs a check on the target Mac |
| 2 Market intelligence | Not started |
| 3 AI analyst team | Not started |
| 4 Debate & consensus | Not started |
| 5 Gold dashboard | Not started |
| 6 Paper trading | Not started |
| 7 Intelligence improvement | Not started |
| 8 Hardening | Not started. Some items were pulled forward: auth, dependency audit, health checks, backups |

**No acceptance criterion from spec §18 has been met yet**, except "no real-money execution is possible", which holds trivially because no execution code exists. Every other criterion depends on Phase 2 or later.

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
- **Not done in Phase 1, though the spec lists them:** rate limiting, WebSockets and alerts. They are scheduled for the phases that first need them (WebSockets in Phase 5, rate limiting in Phase 8).

### Remaining before Phase 2 can start

You need to choose and obtain credentials for at least one XAUUSD data provider (see `docs/API_SUBSCRIPTIONS.md`); the recommended starting point is an OANDA practice account plus a FRED key. You also need a news or calendar source; Finnhub's free tier is the suggested option.
