# AI Trading Intelligence HQ

A locally deployed, multi-agent research and **paper-trading** command centre. It analyses XAUUSD (gold) first and will expand to forex and crypto later.

> **Operating mode: RESEARCH + PAPER TRADING ONLY.** The backend refuses to start with any other `TRADING_MODE`. No broker execution code exists in this release.

Current status: **Phase 1 (Foundation) complete.** See [`DEVELOPMENT_STATUS.md`](DEVELOPMENT_STATUS.md). The analysis, data and trading features are designed in [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md) but are **not implemented yet**.

## Quick start (macOS, Docker Desktop)

1. Install and start Ollama natively, then pull a model:
   ```bash
   ollama pull llama3.1:8b
   ```
2. Start the stack. On first run this creates `.env` with a generated API key and database password:
   ```bash
   ./scripts/start.sh
   ```
3. Open the dashboard at http://localhost:3000. The API docs are at http://localhost:8000/docs (send `X-API-Key: <API_KEY from .env>`).

## Services

| Service | Role |
|---|---|
| `frontend` | Next.js dashboard. Calls the backend server-side, so the API key never reaches the browser. |
| `backend` | FastAPI. Runs Alembic migrations on start. |
| `agent-orchestrator` | Celery worker, `agents` queue, concurrency 1 (one local LLM job at a time) |
| `market-data-worker` / `news-worker` / `paper-trading-worker` | Celery workers for the `market` / `news` / `paper` queues |
| `scheduler` | Celery beat |
| `postgres` | PostgreSQL 16 + TimescaleDB |
| `redis` | Broker, cache and pub/sub |

Ollama runs on the host and is reached at `host.docker.internal:11434`.

## Tests

```bash
docker compose exec backend pytest                 # unit + integration (needs the running stack)
```

```bash
cd frontend && npm ci && npx playwright test       # E2E against http://localhost:3000
```

## Docs

- [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md): architecture, schemas, agent interfaces, LangGraph workflow, model routing and phase plan
- [`docs/API_SUBSCRIPTIONS.md`](docs/API_SUBSCRIPTIONS.md): data, news and LLM providers, and what each one requires
- [`docs/OPERATIONS.md`](docs/OPERATIONS.md): operations, backup and restore, troubleshooting
