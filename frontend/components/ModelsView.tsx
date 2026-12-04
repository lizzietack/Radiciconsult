"use client";
import { PageHeader, Panel, Status } from "@/components/ui";
import type { ModelInfo, TeamConfig, Usage } from "@/lib/types";
import { useApi } from "@/lib/useApi";

export function ModelsView() {
  const m = useApi<{ models: ModelInfo[]; ollama_reachable: boolean; team: TeamConfig }>("llm/models", 60_000);
  const u = useApi<Usage>("llm/usage?hours=24", 60_000);
  if (m.loading && !m.data) return <p className="text-slate-500">loading…</p>;
  if (!m.data) return <p className="text-bear">Backend unreachable: {m.error}</p>;
  return (
    <div className="space-y-4">
      <PageHeader title="Model Management">
        Models come from the registry file (backend/app/llm/models.yaml); role assignments from .env
        (ANALYST_MODEL, STRATEGIST_MODEL, ROLE_MODELS). Unapproved models are never called.
      </PageHeader>
      <Panel title="Role assignments" testId="role-models">
        <div className="tbl-scroll"><table className="tbl">
          <thead><tr><th>Role</th><th>Model</th><th>Where</th><th>Status</th></tr></thead>
          <tbody>
            {m.data.team.roles.map((r) => (
              <tr key={r.role}>
                <td>{r.title}</td>
                <td className="font-mono">{r.model ?? r.model_id}</td>
                <td>{r.local === null ? "—" : r.local ? "local" : "cloud"}</td>
                <td><Status ok={r.usable} label={r.usable ? "usable" : r.problem ?? "unusable"} /></td>
              </tr>
            ))}
            <tr><td>Final judge</td><td className="font-mono">Claude (see Overview)</td><td>cloud</td><td>approved</td></tr>
          </tbody>
        </table></div>
        <p className="mt-2 text-xs text-slate-500">
          Fallbacks: {m.data.team.fallbacks.length ? m.data.team.fallbacks.join(", ") : "none"} · cloud models for analysts: {m.data.team.cloud_llm_enabled ? "enabled" : "disabled"}
        </p>
      </Panel>
      <Panel title="Registry" testId="registry">
        {!m.data.ollama_reachable && <p className="mb-2 text-gold-400">Ollama is not reachable: local models cannot run.</p>}
        <div className="tbl-scroll"><table className="tbl">
          <thead><tr><th>Id</th><th>Model</th><th>Provider</th><th>Approved</th><th>Installed / key</th><th>Cost $/M in·out</th></tr></thead>
          <tbody>
            {m.data.models.map((x) => (
              <tr key={x.id}>
                <td className="font-mono">{x.id}</td>
                <td className="font-mono">{x.model}</td>
                <td>{x.provider}{x.local ? " (local)" : ""}</td>
                <td>{x.approved ? "yes" : "no"}{x.enabled ? "" : " · disabled"}</td>
                <td>{x.local ? (x.installed == null ? "unknown" : x.installed ? "installed" : "not installed") : x.key_configured ? "key set" : "no key"}</td>
                <td className="font-mono">{x.cost_in_per_mtok}·{x.cost_out_per_mtok}</td>
              </tr>
            ))}
          </tbody>
        </table></div>
      </Panel>
      <Panel title="Usage, last 24 h" testId="usage">
        {!u.data || u.data.items.length === 0 ? (
          <p className="text-slate-500">No model calls recorded in the last 24 hours.</p>
        ) : (
          <>
            <div className="tbl-scroll"><table className="tbl">
              <thead><tr><th>Model</th><th>Role</th><th>Outcome</th><th>Calls</th><th>Tokens in/out</th><th>Avg latency</th><th>Est. cost</th></tr></thead>
              <tbody>
                {u.data.items.map((i, k) => (
                  <tr key={k}>
                    <td className="font-mono">{i.model_id}</td><td>{i.role}</td>
                    <td className={i.outcome === "ok" ? "" : "text-gold-400"}>{i.outcome}</td><td>{i.calls}</td>
                    <td className="font-mono">{i.tokens_in}/{i.tokens_out}</td>
                    <td>{i.avg_latency_ms == null ? "—" : `${(i.avg_latency_ms / 1000).toFixed(1)} s`}</td>
                    <td className="font-mono">${i.est_cost_usd.toFixed(4)}</td>
                  </tr>
                ))}
              </tbody>
            </table></div>
            <p className="mt-2 text-xs text-slate-500">Total: {u.data.total_calls} calls, ${u.data.total_cost_usd.toFixed(4)} estimated.</p>
          </>
        )}
      </Panel>
    </div>
  );
}
