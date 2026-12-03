import { Status } from "@/components/ui";
import type { ProviderStatus } from "@/lib/types";
import { fmtTime } from "@/lib/time";

const LABEL: Record<string, string> = {
  ok: "ok", degraded: "degraded", not_configured: "not configured (add key to .env)", never_run: "waiting for first sync",
  auth_error: "authentication failed", access_denied: "not included in plan", rate_limited: "rate limited",
  unavailable: "unreachable", bad_response: "bad response",
};

export function ProviderStatusList({ providers }: { providers: Record<string, ProviderStatus> }) {
  return (
    <ul className="space-y-2">
      {Object.values(providers).map((p) => (
        <li key={p.provider} data-testid={`provider-${p.provider}`}>
          <div className="flex justify-between">
            <span className="uppercase tracking-wide text-slate-400">{p.provider}</span>
            <Status ok={p.state === "ok" ? true : p.state === "never_run" ? null : false} label={LABEL[p.state] ?? p.state} />
          </div>
          {Object.entries(p.jobs).map(([job, j]) => (
            <div key={job} className="flex justify-between pl-3 font-mono text-xs text-slate-500">
              <span>{job}</span>
              <span title={j.detail ?? ""}>{j.state}{j.last_success ? ` · ok ${fmtTime(j.last_success)}` : ""}</span>
            </div>
          ))}
        </li>
      ))}
    </ul>
  );
}
