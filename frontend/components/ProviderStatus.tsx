import { Status } from "@/components/ui";
import type { ProviderStatus } from "@/lib/types";
import { providerName } from "@/lib/providers";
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
            <span className="tracking-wide text-slate-400">{providerName(p.provider)}{p.role === "market_data" ? " · prices" : ""}</span>
            <Status ok={p.state === "ok" ? true : p.state === "never_run" ? null : false} label={LABEL[p.state] ?? p.state} />
          </div>
          {p.credits && (
            <div data-testid={`credits-${p.provider}`} className="flex justify-between pl-3 font-mono text-xs text-slate-500">
              <span>API credits</span>
              <span>today {p.credits.day_used}/{p.credits.day_limit} · this min {p.credits.minute_used}/{p.credits.minute_limit}</span>
            </div>
          )}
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
