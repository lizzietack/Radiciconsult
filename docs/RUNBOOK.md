# Runbook: running the HQ day to day

Short answers for everyday use and for when something shows red. The detailed reference is
[OPERATIONS.md](OPERATIONS.md). All commands run in PowerShell in the HQ folder.

## Every day

| What | How |
|---|---|
| Start | `docker compose up -d` (after `git pull`: `docker compose up -d --build`) |
| Stop | `docker compose down` (your data stays) |
| Forex prices | MetaTrader 5 open and logged in, and the bridge window open: `powershell -ExecutionPolicy Bypass -File scripts\mt5-bridge.ps1` |
| Dashboard | http://localhost:3000 |
| Is everything up? | `docker compose ps`: every service should say `healthy` |
| Backup | `powershell -ExecutionPolicy Bypass -File scripts\backup.ps1` (weekly; also before upgrades) |

## Alerts that mean something stopped

The **Stalled price feeds and workers** alert rule (on by default, sent to Telegram at the default
"warning and above" setting) reports:

- **"EURUSD prices stopped (mt5)"**: MetaTrader 5 or the bridge window was closed, or the PC slept.
  Open MT5, start the bridge again, then Live Markets > **Check bridge**.
- **"BTCUSD prices stopped (binance)"**: the internet connection, or Binance blocking the region.
- **"XAUUSD prices stopped (twelvedata)"**: the Twelve Data key or credits (Overview > Data providers).
- **"The news worker has stopped reporting"** (or market, paper, agents): restart it with the command in
  the alert, for example `docker compose restart news-worker`. If it keeps stopping:
  `docker compose logs --tail 200 news-worker`.

These alerts come once per stall. A market that is closed (forex at the weekend) never counts as stalled.
The alert scan itself runs on the paper worker, so if **that** worker stops, nothing reports it: check
`docker compose ps` now and then.

## When something shows red

| Symptom | Check | Fix |
|---|---|---|
| Dashboard does not load | `docker compose ps` | `docker compose up -d`; if a service keeps restarting, `docker compose logs --tail 200 <service>` |
| A service shows `unhealthy` or restarting | `docker compose logs --tail 200 <service>` | `docker compose restart <service>`. Each service has a memory ceiling; one that hits it is restarted automatically |
| "Check bridge": not reachable | Is the bridge window open? | Start it again. If it is open: `MT5_BRIDGE_HOST=0.0.0.0` in `.env`, restart the bridge and `docker compose up -d` |
| Bridge stops with "Cannot listen on ..." | The port is taken or reserved | Set `MT5_BRIDGE_PORT` and `MT5_BRIDGE_URL` to another port (both), restart both |
| "Server clock: not known yet" | Is forex open? (opens Sunday 22:00 Accra time, closes Friday 22:00; an hour earlier in US summer time) | Wait for the market to open, then Check bridge again |
| Analysis gives NO TRADE "data missing/stale" | Live Markets > Data column | Wait for prices to catch up (Refresh), then Run analysis again |
| "too many changes in a minute" | You (or a page) sent many changes quickly | Wait a minute |
| Disk filling up | `docker system df` | `docker image prune` removes old builds. Quotes older than 180 days are dropped automatically |

## Upgrading

1. Backup: `powershell -ExecutionPolicy Bypass -File scripts\backup.ps1`
2. `git pull`
3. `docker compose up -d --build` (database changes apply automatically on start)
4. Check `docker compose ps` and the dashboard.

To go back: `git checkout <previous commit>`, `docker compose up -d --build`, and if the database was
changed, restore the backup with `scripts\restore.ps1`.

## What is kept, and for how long

- Bars (candles), decisions, reports, paper trades, alerts and settings changes: kept in full.
- Quotes (one per market per minute): compressed after 14 days, deleted after 180 days.
- Logs: each service keeps at most 5 files of 10 MB.
