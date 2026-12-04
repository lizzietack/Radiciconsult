import { AutoRefresh } from "@/components/AutoRefresh";
import { Kpi, PageHeader, Panel, Row, Status, Unavailable } from "@/components/ui";
import { backendGet } from "@/lib/backend";
import { fmtClock, fmtTime } from "@/lib/time";
import { PROVIDER_KEY, fmtSpread, marketProvider, providerName } from "@/lib/providers";
import { DataQuality } from "@/components/DataQuality";
import { DECISION_CLS, DecisionSummary, decisionLabel } from "@/components/Decision";
import { OpenPosition } from "@/components/PaperView";
import { pnlCls, usd } from "@/lib/paper";
import { ProviderStatusList } from "@/components/ProviderStatus";
import type { Accuracy, AlertFeed, PaperAccount, ConsensusLatest, EconEvent, JudgeLatest, AnalysisLatest, Monitor, ProviderStatus, Quote, Snapshot } from "@/lib/types";

type GoldSummary = { quote: Quote | null; daily: { change: number; change_pct: number } | null };

export const dynamic = "force-dynamic";

type Ready = { status: string; checks: Record<string, { ok: boolean; [k: string]: unknown }> };
type Info = { trading_mode: string; broker_execution: string; cloud_llm_enabled: boolean; server_time_utc: string; phase: number };
type Ollama = {
  reachable: boolean; base_url: string; version: string | null; error: string | null;
  models: { name: string; size_gb: number; parameter_size: string | null; quantization: string | null }[];
  loaded_models: string[]; default_model: string; default_model_available: boolean;
};
type Workers = {
  workers?: string[]; queues: Record<string, string[]>;
  heartbeats?: Record<string, { at: string; host: string } | null>; error?: string;
  busy?: Record<string, { task: string; stage: string; at: string }>;
};

export default async function Overview() {
  const [ready, info, ollama, workers, gold, providers, events, judge, team, decision, mon, snap, paper, acc, alerts] = await Promise.all([
    backendGet<Ready>("/health/ready"),
    backendGet<Info>("/api/v1/system/info"),
    backendGet<Ollama>("/api/v1/system/ollama"),
    backendGet<Workers>("/api/v1/system/workers"),
    backendGet<GoldSummary>("/api/v1/market/summary/XAUUSD"),
    backendGet<Record<string, ProviderStatus>>("/api/v1/providers"),
    backendGet<EconEvent[]>("/api/v1/calendar?days_back=0&days_ahead=2&min_importance=high"),
    backendGet<JudgeLatest>("/api/v1/judge/XAUUSD/latest"),
    backendGet<AnalysisLatest>("/api/v1/analysis/XAUUSD/latest"),
    backendGet<ConsensusLatest>("/api/v1/consensus/XAUUSD/latest"),
    backendGet<Monitor>("/api/v1/analysis/XAUUSD/monitor?limit=1"),
    backendGet<Snapshot>("/api/v1/market/snapshots/XAUUSD/latest"),
    backendGet<PaperAccount>("/api/v1/paper/account"),
    backendGet<Accuracy>("/api/v1/predictions/XAUUSD/accuracy"),
    backendGet<AlertFeed>("/api/v1/alerts?limit=1"),
  ]);
  const q = gold.ok ? gold.data.quote : null;
  const daily = gold.ok ? gold.data.daily : null;
  const c = decision.ok ? decision.data.consensus : null;
  const acct = paper.ok ? paper.data.account : null;
  const cl = acc.ok ? acc.data.claude : null;
  const lastRun = mon.ok ? mon.data.runs[0] : undefined;

  return (
    <div className="space-y-4">
      <AutoRefresh seconds={15} />
      <PageHeader title="Overview">The current decision, the analyst team, data quality and platform status.</PageHeader>

      <div className="grid grid-cols-2 gap-3 md:grid-cols-3 xl:grid-cols-5" data-testid="kpis">
        <Kpi
          label="Gold · XAUUSD"
          href="/gold"
          testId="kpi-gold"
          value={q ? q.mid.toFixed(2) : "—"}
          sub={q && daily ? (
            <span className={daily.change >= 0 ? "text-bull" : "text-bear"}>
              {daily.change >= 0 ? "▲ +" : "▼ "}{daily.change.toFixed(2)} ({daily.change_pct.toFixed(2)}%) today
            </span>
          ) : q ? `as of ${fmtClock(q.ts)}` : "no price stored"}
        />
        <Kpi
          label="Team decision"
          href="/consensus"
          testId="kpi-decision"
          tone={c ? DECISION_CLS[c.decision] ?? "" : ""}
          value={c ? decisionLabel(c.decision) : "—"}
          sub={c ? `decided ${fmtClock(c.created_at)}` : decision.ok ? "no decision yet" : "unavailable"}
        />
        <Kpi
          label="Paper equity"
          href="/paper"
          testId="kpi-equity"
          value={acct ? usd(acct.equity) : "—"}
          sub={acct ? <span className={pnlCls(acct.return_pct)}>{acct.return_pct > 0 ? "▲ +" : acct.return_pct < 0 ? "▼ " : ""}{acct.return_pct.toFixed(2)}% since start</span> : "unavailable"}
        />
        <Kpi
          label="Claude's hit rate"
          href="/performance"
          testId="kpi-accuracy"
          value={cl && cl.hit_rate_pct != null ? `${cl.hit_rate_pct.toFixed(0)}%` : "—"}
          sub={cl ? (cl.scored ? `${cl.hits} of ${cl.scored} checked calls right` : "no call checked yet") : "unavailable"}
        />
        <Kpi
          label="Unread alerts"
          href="/alerts"
          testId="kpi-alerts"
          tone={alerts.ok && alerts.data.unread ? "text-gold-300" : ""}
          value={alerts.ok ? String(alerts.data.unread) : "—"}
          sub={alerts.ok ? (alerts.data.enabled ? "rules checked every minute" : "alert scanning is off") : "unavailable"}
        />
      </div>

      <div className="grid gap-4 md:grid-cols-2 xl:grid-cols-3">
        <Panel title="Team decision · XAUUSD" testId="panel-decision">
          {decision.ok ? <DecisionSummary c={decision.data.consensus} /> : <Status ok={false} label={`Unavailable (${decision.error})`} />}
        </Panel>
        <Panel title="Analyst runs" testId="panel-runs">
          {mon.ok ? (
            <>
              <Row k="last run" v={lastRun ? `${fmtTime(lastRun.started_at)} · ${lastRun.status}` : "none yet"} />
              {lastRun && <Row k="took · cost" v={`${lastRun.minutes ?? "—"} min · $${lastRun.usage.cost_usd.toFixed(3)}`} />}
              <Row k="next scheduled" v={mon.data.schedule.interval_minutes === 0 ? "on request only" : !mon.data.schedule.market_open ? "when the market opens" : mon.data.schedule.next_estimate ? `≈ ${fmtTime(mon.data.schedule.next_estimate)}` : "—"} />
              <Row k="today" v={`${mon.data.today.runs} runs · $${mon.data.today.cost_usd.toFixed(2)}`} />
              <a href="/analysts" className="mt-2 inline-block text-xs text-gold-400 hover:underline">AI Analyst Team →</a>
            </>
          ) : <Status ok={false} label={`Unavailable (${mon.error})`} />}
        </Panel>
        <Panel title="Data quality" testId="panel-data-quality">
          {snap.ok ? <DataQuality snap={snap.data} compact /> : <p className="text-slate-500">No data snapshot yet. One is taken at the start of every analyst run.</p>}
        </Panel>
        <Panel title="Platform" testId="panel-platform">
          {ready.ok ? (
            <>
              {Object.entries(ready.data.checks).map(([name, c]) => (
                <Row key={name} k={name} v={<Status ok={c.ok} label={c.ok ? "healthy" : "down"} />} />
              ))}
              {"timescaledb" in (ready.data.checks.database ?? {}) && (
                <Row k="timescaledb" v={String(ready.data.checks.database.timescaledb ?? "not installed")} />
              )}
              <Row k="schema" v={String(ready.data.checks.database?.migration ?? "—")} />
            </>
          ) : (
            <Status ok={false} label={`Backend unreachable (${ready.error})`} />
          )}
        </Panel>

        <Panel title="Operating mode" testId="panel-mode">
          {info.ok ? (
            <>
              <Row k="mode" v={info.data.trading_mode.toUpperCase()} />
              <Row k="broker execution" v={info.data.broker_execution} />
              <Row k="final judge" v={judge.ok && judge.data.judge.configured && judge.data.judge.enabled ? `Claude (${judge.data.judge.model})` : "off"} />
              <Row k="analyst team" v={team.ok ? (team.data.team.enabled ? `${team.data.team.roles.length} roles · ${team.data.run ? `last run ${team.data.run.status}` : "no run yet"}` : "off") : "—"} />
              <Row k="cloud LLMs for analysts" v={info.data.cloud_llm_enabled ? "enabled" : "disabled (local only)"} />
              <Row k="server time" v={fmtTime(info.data.server_time_utc)} />
            </>
          ) : (
            <Status ok={false} label={`Unavailable (${info.error})`} />
          )}
        </Panel>

        <Panel title="Local AI (Ollama)" testId="panel-ollama">
          {!ollama.ok ? (
            <Status ok={false} label={`Unavailable (${ollama.error})`} />
          ) : (
            <>
              <Row k="status" v={<Status ok={ollama.data.reachable} label={ollama.data.reachable ? `reachable v${ollama.data.version}` : "unreachable"} />} />
              <Row k="endpoint" v={ollama.data.base_url} />
              <Row k="default model" v={`${ollama.data.default_model} ${ollama.data.default_model_available ? "✓" : "(not pulled)"}`} />
              <Row k="loaded in memory" v={ollama.data.loaded_models.join(", ") || "none"} />
              {ollama.data.error && <p className="mt-2 break-all text-xs text-bear">{ollama.data.error}</p>}
              {ollama.data.reachable && (
                <ul className="mt-2 space-y-0.5 font-mono text-xs text-slate-400">
                  {ollama.data.models.length === 0 && <li>No models pulled.</li>}
                  {ollama.data.models.map((m) => (
                    <li key={m.name}>{m.name} · {m.parameter_size ?? "?"} · {m.size_gb} GB</li>
                  ))}
                </ul>
              )}
            </>
          )}
        </Panel>

        <Panel title="Workers" testId="panel-workers">
          {!workers.ok ? (
            <Status ok={false} label={`Unavailable (${workers.error})`} />
          ) : (
            Object.entries(workers.data.queues).map(([q, consumers]) => {
              const hb = workers.data.heartbeats?.[q];
              const busy = workers.data.busy?.[q];
              const beat = hb ? `last beat ${fmtClock(hb.at)}` : busy ? `busy: ${busy.task}: ${busy.stage}` : "last beat pending";
              return (
                <Row key={q} k={q}
                  v={<Status ok={consumers.length > 0} label={consumers.length ? `online · ${beat}` : "no consumer"} />} />
              );
            })
          )}
        </Panel>

        <Panel title="XAUUSD" testId="panel-xau">
          {gold.ok && gold.data.quote ? (
            <>
              <div className="font-mono text-2xl text-white">{gold.data.quote.mid.toFixed(2)}</div>
              {gold.data.daily && (
                <div className={`font-mono text-xs ${gold.data.daily.change >= 0 ? "text-bull" : "text-bear"}`}>
                  {gold.data.daily.change >= 0 ? "+" : ""}{gold.data.daily.change.toFixed(2)} ({gold.data.daily.change_pct.toFixed(2)}%) today
                </div>
              )}
              <Row k="spread" v={fmtSpread(gold.data.quote, 2)} />
              <Row k="as of" v={fmtTime(gold.data.quote.ts)} />
              <Row k="source" v={providerName(gold.data.quote.provider)} />
            </>
          ) : (
            <Unavailable what={`Gold pricing (configure ${PROVIDER_KEY[(providers.ok && marketProvider(providers.data)) || "twelvedata"]})`} />
          )}
        </Panel>
        <Panel title="Data providers" testId="panel-providers">
          {providers.ok ? <ProviderStatusList providers={providers.data} /> : <Status ok={false} label={`Unavailable (${providers.error})`} />}
        </Panel>
        <Panel title="Upcoming high-impact events (48h)" testId="panel-events">
          {events.ok && events.data.length ? (
            <ul className="space-y-1.5">
              {events.data.slice(0, 6).map((e) => (
                <li key={e.id} className="text-xs">
                  <span className="font-mono text-slate-400">{e.time_known ? fmtTime(e.scheduled_at) : `${e.scheduled_at.slice(0, 10)} (time TBC)`}</span>
                  <div>{e.country} · {e.event}</div>
                </li>
              ))}
            </ul>
          ) : events.ok ? (
            <p className="text-slate-500">None stored for the next 48 hours.</p>
          ) : (
            <Status ok={false} label={`Unavailable (${events.error})`} />
          )}
        </Panel>
        <Panel title="Active paper positions" testId="panel-paper">
          {paper.ok ? (
            <>
              <OpenPosition p={paper.data.open_position} compact />
              <Row k="paper equity" v={<>{usd(paper.data.account.equity)} <span className={pnlCls(paper.data.account.return_pct)}>({paper.data.account.return_pct > 0 ? "+" : ""}{paper.data.account.return_pct.toFixed(2)}%)</span></>} />
              <p className="mt-1 text-xs text-slate-500">Simulated account; no broker.</p>
            </>
          ) : (
            <Status ok={false} label={`Unavailable (${paper.error})`} />
          )}
        </Panel>
      </div>
    </div>
  );
}
