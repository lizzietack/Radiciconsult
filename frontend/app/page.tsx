import { AutoRefresh } from "@/components/AutoRefresh";
import { Panel, Row, Status, Unavailable } from "@/components/ui";
import { backendGet } from "@/lib/backend";
import { fmtClock, fmtTime } from "@/lib/time";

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
};

export default async function Overview() {
  const [ready, info, ollama, workers] = await Promise.all([
    backendGet<Ready>("/health/ready"),
    backendGet<Info>("/api/v1/system/info"),
    backendGet<Ollama>("/api/v1/system/ollama"),
    backendGet<Workers>("/api/v1/system/workers"),
  ]);

  return (
    <div className="space-y-5">
      <AutoRefresh seconds={15} />
      <div>
        <h1 className="text-lg font-semibold">Overview</h1>
        <p className="text-sm text-slate-400">Foundation status. Market panels populate once Phase 2 data providers are configured.</p>
      </div>

      <div className="grid gap-4 md:grid-cols-2 xl:grid-cols-3">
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
              <Row k="cloud LLMs" v={info.data.cloud_llm_enabled ? "enabled" : "disabled"} />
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
              return (
                <Row key={q} k={q}
                  v={<Status ok={consumers.length > 0} label={consumers.length ? `online · last beat ${hb ? fmtClock(hb.at) : "pending"}` : "no consumer"} />} />
              );
            })
          )}
        </Panel>

        <Panel title="XAUUSD"><Unavailable what="Gold pricing (Phase 2 provider)" /></Panel>
        <Panel title="Latest AI consensus"><Unavailable what="Consensus (Phase 4)" /></Panel>
        <Panel title="Upcoming high-impact events"><Unavailable what="Economic calendar (Phase 2)" /></Panel>
        <Panel title="Active paper positions"><Unavailable what="Paper trading (Phase 6)" /></Panel>
      </div>
    </div>
  );
}
