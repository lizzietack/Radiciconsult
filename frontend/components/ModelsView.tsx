"use client";
import { Panel, Status } from "@/components/ui";
import type { ModelInfo, TeamConfig, Usage } from "@/lib/types";
import { useApi } from "@/lib/useApi";

export function ModelsView() {
  const m = useApi<{ models: ModelInfo[]; ollama_reachable: boolean; team: TeamConfig }>("llm/models", 60_000);
  const u = useApi<Usage>("llm/usage?hours=24", 60_000);
  if (m.loading && !m.data) return <p className="text-slate-500">loading…</p>;
  if (!m.data) return <p className="text-bear">Backend unreachable: {m.error}</p>;
  return (
    <div className="space-y-4">
      <div>
        <h1 className="text-lg font-semibold">Model Management</h1>
        <p className="text-sm text-slate-400">
          Models come from the registry file (backend/app/llm/models.yaml); role assignments from .env
          (ANALYST_MODEL, STRATEGIST_MODEL, ROLE_MODELS). Unapproved models are never called.
        </p>
      </div>
      <Panel title="Role assignments" testId="role-models">
        <table className="w-full text-left text-xs">
          <thead className="text-slate-500"><tr><th className="py-1">Role</th><th>Model</th><th>Where</th><th>Status</th></tr></thead>
          <tbody>
            {m.data.team.roles.map((r) => (
              <tr key={r.role} className="border-t border-ink-700">
                <td className="py-1">{r.title}</td>
                <td className="font-mono">{r.model ?? r.model_id}</td>
                <td>{r.local === null ? "—" : r.local ? "local" : "cloud"}</td>
                <td><Status ok={r.usable} label={r.usable ? "usable" : r.problem ?? "unusable"} /></td>
              </tr>
            ))}
            <tr className="border-t border-ink-700"><td className="py-1">Final judge</td><td className="font-mono">Claude (see Overview)</td><td>cloud</td><td>approved</td></tr>
          </tbody>
        </table>
        <p className="mt-2 text-xs text-slate-500">
          Fallbacks: {m.data.team.fallbacks.length ? m.data.team.fallbacks.join(", ") : "none"} · cloud models for analysts: {m.data.team.cloud_llm_enabled ? "enabled" : "disabled"}
        </p>
      </Panel>
      <Panel title="Registry" testId="registry">
        {!m.data.ollama_reachable && <p className="mb-2 text-gold-400">Ollama is not reachable: local models cannot run.</p>}
        <table className="w-full text-left text-xs">
          <thead className="text-slate-500"><tr><th className="py-1">Id</th><th>Model</th><th>Provider</th><th>Approved</th><th>Installed / key</th><th>Cost $/M in·out</th></tr></thead>
          <tbody>
            {m.data.models.map((x) => (
              <tr key={x.id} className="border-t border-ink-700">
                <td className="py-1 font-mono">{x.id}</td>
                <td className="font-mono">{x.model}</td>
                <td>{x.provider}{x.local ? " (local)" : ""}</td>
                <td>{x.approved ? "yes" : "no"}{x.enabled ? "" : " · disabled"}</td>
                <td>{x.local ? (x.installed == null ? "unknown" : x.installed ? "installed" : "not installed") : x.key_configured ? "key set" : "no key"}</td>
                <td className="font-mono">{x.cost_in_per_mtok}·{x.cost_out_per_mtok}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </Panel>
      <Panel title="Usage, last 24 h" testId="usage">
        {!u.data || u.data.items.length === 0 ? (
          <p className="text-slate-500">No model calls recorded in the last 24 hours.</p>
        ) : (
          <>
            <table className="w-full text-left text-xs">
              <thead className="text-slate-500"><tr><th className="py-1">Model</th><th>Role</th><th>Outcome</th><th>Calls</th><th>Tokens in/out</th><th>Avg latency</th><th>Est. cost</th></tr></thead>
              <tbody>
                {u.data.items.map((i, k) => (
                  <tr key={k} className="border-t border-ink-700">
                    <td className="py-1 font-mono">{i.model_id}</td><td>{i.role}</td>
                    <td className={i.outcome === "ok" ? "" : "text-gold-400"}>{i.outcome}</td><td>{i.calls}</td>
                    <td className="font-mono">{i.tokens_in}/{i.tokens_out}</td>
                    <td>{i.avg_latency_ms == null ? "—" : `${(i.avg_latency_ms / 1000).toFixed(1)} s`}</td>
                    <td className="font-mono">${i.est_cost_usd.toFixed(4)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
            <p className="mt-2 text-xs text-slate-500">Total: {u.data.total_calls} calls, ${u.data.total_cost_usd.toFixed(4)} estimated.</p>
          </>
        )}
      </Panel>
    </div>
  );
}
