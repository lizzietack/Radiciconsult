# Operations

## Start / stop

```bash
./scripts/start.sh
```

```bash
docker compose ps
```

```bash
docker compose logs -f backend agent-orchestrator
```

```bash
docker compose down              # keeps data volumes
```

```bash
docker compose down -v           # DESTROYS database and redis volumes
```

## Ollama

Ollama runs natively on macOS, outside Docker. Containers reach it at `http://host.docker.internal:11434`.

```bash
./scripts/check_ollama.sh        # checks from the host and from inside the backend container
```

Memory guidance for 24 GB of unified memory:

- Docker Desktop's VM memory and Ollama's model memory come from the same pool. Give Docker about 6 GB; the stack uses well under 2 GB at idle.
- Keep `AGENT_CONCURRENCY=1` so only one local model runs inference at a time. An 8B Q4 model needs about 5 GB, and a 14B Q4 model about 9 GB. Running two 14B models at once will cause memory pressure.
- In Phase 3 the router will set `keep_alive` per request, so idle models unload.

If the backend reports Ollama as unreachable:

1. Run `ollama serve`, or start the Ollama app.
2. Run `curl localhost:11434/api/version` on the host.
3. Make sure no firewall blocks the Docker VM from reaching the host.

## Backups

```bash
./scripts/backup.sh                                   # writes ./backups/hq_<UTC timestamp>.dump, keeps the newest 14
```

```bash
./scripts/restore.sh backups/hq_20261203T092447Z.dump # interactive confirmation; stops app services while restoring
```

`pg_dump` prints warnings about circular foreign keys on TimescaleDB catalog tables. These are expected. The restore script wraps `pg_restore` in `timescaledb_pre_restore()` / `timescaledb_post_restore()`, as TimescaleDB requires.

For scheduled backups, add a `cron` or `launchd` entry on the Mac that runs `scripts/backup.sh` every day. Copy `./backups` somewhere off the machine.

## Security notes

- All published ports bind to `127.0.0.1` only.
- Every `/api/v1` route needs the `X-API-Key` header. If `API_KEY` is unset, the API fails closed and returns 503.
- The frontend reads `BACKEND_API_KEY` from server-side environment variables only. An E2E test checks that the key never appears in HTML or JS sent to the browser.
- To rotate the key, edit `API_KEY` in `.env`, then run `docker compose up -d` to recreate the containers.

## Building behind a TLS-intercepting proxy

Both Dockerfiles accept an optional BuildKit secret, `extra_ca`, holding a CA bundle:

```bash
docker build --secret id=extra_ca,src=/path/to/ca.pem -t trading-hq-backend:local backend
```
