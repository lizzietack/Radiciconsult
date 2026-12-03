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

## Claude judge

- The Overview and Gold pages show the latest verdict, its confidence, the model that answered and the calls used today.
- Ask for a verdict now (counts toward the daily cap): `POST /api/v1/judge/XAUUSD` with the `X-API-Key` header. The response has a `task_id`; poll `GET /api/v1/sync/result/{task_id}`.
- History: `GET /api/v1/judge/XAUUSD?limit=20`. Every verdict, skip and error is kept (the table is append-only).
- A verdict marked **Not judged** means the snapshot failed validation (for example stale data), so Claude was not called. **Judge failed** shows the reason: `auth_error` (wrong key), `rate_limited`, `refused`, `invalid verdict`, `unavailable`.
- The dashboard cannot trigger a verdict: the browser proxy is read-only, so page visits never spend API credit.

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
- The browser talks only to the frontend's read-only proxy (`/api/hq/...`). The proxy accepts GET only and forwards only an allowlist of read paths.
- Provider keys are used only inside backend containers.
- News text is treated as untrusted. Markup and control characters are stripped, and the text is never used as instructions.

## Building behind a TLS-intercepting proxy

Both Dockerfiles accept an optional BuildKit secret, `extra_ca`, holding a CA bundle:

```bash
docker build --secret id=extra_ca,src=/path/to/ca.pem -t trading-hq-backend:local backend
```
