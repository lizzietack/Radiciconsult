# AI Trading Intelligence HQ

A locally deployed, multi-agent research and **paper-trading** command centre. It analyses XAUUSD (gold) first and will expand to forex and crypto later.

> **Operating mode: RESEARCH + PAPER TRADING ONLY.** The backend refuses to start with any other `TRADING_MODE`. There is no broker execution code. Market data providers are only ever read from.

Runs on **macOS, Windows and Linux** with Docker. Current status is in [`DEVELOPMENT_STATUS.md`](DEVELOPMENT_STATUS.md): Phase 1 (foundation) and Phase 2 (market intelligence) are built. The AI analysts, debate, consensus and paper trading are designed in [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md) but **not implemented yet**.

## Requirements

| | macOS | Windows 10/11 | Linux |
|---|---|---|---|
| Docker | Docker Desktop | Docker Desktop with the WSL 2 backend | Docker Engine + Compose plugin |
| Ollama | Native app ([ollama.com](https://ollama.com)) | Native Windows app | Native install |
| Scripts | `scripts/*.sh` | `scripts\*.ps1` (PowerShell 5.1 or 7) | `scripts/*.sh` |

## Quick start

1. Install Ollama and pull a model:
   ```bash
   ollama pull llama3.1:8b
   ```
2. Get the data provider keys (all have free options). See [`docs/API_SUBSCRIPTIONS.md`](docs/API_SUBSCRIPTIONS.md):
   - **Twelve Data** API key (gold prices and candles; the free plan works). OANDA's v20 API is supported as an alternative.
   - **FRED** API key (yields, real yields, inflation, dollar index proxy)
   - **Finnhub** API key (news; the economic calendar if your plan includes it)
   - **Anthropic** API key (optional): Claude gives the final judgement of market direction. Billed per use; see the cost estimate in the same document.
3. Start the stack. On first run this creates `.env` with a generated API key and database password.

   macOS / Linux:
   ```bash
   ./scripts/start.sh
   ```
   Windows (PowerShell):
   ```powershell
   powershell -ExecutionPolicy Bypass -File scripts\start.ps1
   ```
4. Put your provider keys into `.env` (`TWELVEDATA_API_KEY`, `FRED_API_KEY`, `FINNHUB_API_KEY`), then apply them:
   ```bash
   docker compose up -d
   ```
5. Open http://localhost:3000. The **Data providers** panel on the Overview shows whether each key works.

Data starts syncing automatically. To trigger a sync immediately, call `POST /api/v1/sync/{quotes|candles|macro|news|calendar}` with the `X-API-Key` header. API docs are at http://localhost:8000/docs.

### Windows notes

- Clone with Git for Windows. `.gitattributes` keeps shell scripts in LF line endings, and the backend image strips CRLF from its entrypoint in case your checkout converted it anyway.
- Run commands from PowerShell in the repository folder. `docker compose` works the same as on macOS.
- If containers cannot reach Ollama, allow port 11434 through Windows Defender Firewall for private networks. `scripts\check_ollama.ps1` tests both paths.

## Services

| Service | Role |
|---|---|
| `frontend` | Next.js dashboard. The API key stays on its server side, behind a read-only proxy. |
| `backend` | FastAPI. Runs migrations on start. |
| `agent-orchestrator` | Celery worker, `agents` queue, concurrency 1 (one local LLM job at a time) |
| `market-data-worker` | Twelve Data (or OANDA) candles (M5–W1) and quotes; FRED macro series |
| `news-worker` | Finnhub news; economic calendar (Finnhub and FRED release dates) |
| `paper-trading-worker` | `paper` queue (Phase 6) |
| `scheduler` | Celery beat (sync schedules) |
| `postgres` | PostgreSQL 16 + TimescaleDB |
| `redis` | Broker, cache, provider status |

## Tests

```bash
docker compose exec backend pytest                              # unit + integration against the running stack
```

Run the tests against the real provider APIs, using the keys from `.env`:

```bash
docker compose exec -e LIVE_PROVIDER_TESTS=1 backend pytest tests/live -v
```

Check that every analyst role gets a valid report from your local Ollama model (takes several minutes, no Claude calls):

```bash
docker compose exec -e LIVE_OLLAMA_TESTS=1 backend pytest tests/live/test_live_ollama.py -v -s
```

```bash
cd frontend && npm ci && npx playwright test                    # E2E against http://localhost:3000
```

## Docs

- [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md): architecture, schemas, agent interfaces, LangGraph workflow, model routing and phase plan
- [`docs/API_SUBSCRIPTIONS.md`](docs/API_SUBSCRIPTIONS.md): providers, plans and limits
- [`docs/OPERATIONS.md`](docs/OPERATIONS.md): operations, memory sizing, backup and restore, troubleshooting
