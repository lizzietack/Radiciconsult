"use client";
import { DECISION_CLS, decisionLabel } from "@/components/Decision";
import { Panel, Row } from "@/components/ui";
import { fmtTime } from "@/lib/time";
import type { Monitor, MonitorRun, Position } from "@/lib/types";
import { useApi } from "@/lib/useApi";

const SHORT: Record<string, string> = {
  technical: "Technical", fundamental: "Fundamental", news: "News", sentiment: "Sentiment", quant: "Quant",
  liquidity: "Liquidity", intermarket: "Intermarket", risk: "Risk Officer", strategist: "Strategist",
};
// Text symbol as well as colour, so a position is readable without colour.
const SYM: Record<string, [string, string]> = {
  bullish: ["▲", "text-bull"], bearish: ["▼", "text-bear"], neutral: ["•", "text-slate-400"], withdrawn: ["×", "text-gold-400"],
};

function Cell({ p, before, decision }: { p: Position | null; before: Position | null; decision: string | null }) {
  if (!p) return <span className="text-slate-600">—</span>;
  const [s, cls] = SYM[p.bias] ?? ["?", ""];
  const changed = before && decision && before.bias !== p.bias;
  const title = `${p.bias}${p.confidence != null ? ` ${p.confidence}%` : ""}${decision ? ` (after debate: ${decision}${changed ? `, was ${before?.bias}` : ""})` : ""}`;
  return (
    <span title={title} className={`${cls} ${changed ? "rounded ring-1 ring-gold-500 px-0.5" : ""}`}>
      {s}{p.confidence != null && p.bias !== "withdrawn" ? <span className="text-[10px] text-slate-500">{p.confidence}</span> : null}
    </span>
  );
}

function Problems({ r }: { r: MonitorRun }) {
  const items = [
    r.error && `error: ${r.error}`,
    r.withdrawn.length > 0 && `withdrawn: ${r.withdrawn.join(", ")}`,
    r.debate.failed_turns > 0 && `${r.debate.failed_turns} debate turn(s) failed`,
    r.debate.not_reassessed > 0 && `${r.debate.not_reassessed} not reassessed`,
    r.usage.failed_calls > 0 && `${r.usage.failed_calls} failed call(s), retried`,
    r.fallbacks.length > 0 && `fallback: ${r.fallbacks.join(", ")}`,
  ].filter(Boolean) as string[];
  if (!items.length) return <span className="text-slate-500">none</span>;
  return <span className="text-gold-400">{items.join(" · ")}</span>;
}

export function MonitorView() {
  const m = useApi<Monitor>("analysis/XAUUSD/monitor?limit=24", 60_000);
  if (!m.data) return <Panel title="Monitoring"><p className="text-slate-500">{m.loading ? "Loading…" : `Unavailable (${m.error})`}</p></Panel>;
  const { runs, roles, schedule: s, today } = m.data;
  const cols = [...runs].reverse(); // oldest → newest, left to right
  return (
    <div className="space-y-4">
      <div className="grid gap-4 md:grid-cols-2">
        <Panel title="Schedule" testId="schedule">
          <Row k="runs" v={s.interval_minutes ? `every ${s.interval_minutes} min while the market is open` : "on request only"} />
          <Row k="market" v={s.market_open ? "open" : "closed (scheduled runs skip)"} />
          <Row k="next scheduled run" v={s.next_estimate ? `≈ ${fmtTime(s.next_estimate)}` : "—"} />
          <p className="text-xs text-slate-500">Estimated from the last scheduled run; the timer restarts when the scheduler restarts.</p>
        </Panel>
        <Panel title="Today (since 00:00 UTC)" testId="today">
          <Row k="runs" v={today.runs} />
          <Row k="model calls" v={today.calls} />
          <Row k="estimated cost" v={`$${today.cost_usd.toFixed(2)}`} />
        </Panel>
      </div>

      <Panel title="Positions across runs" testId="positions-grid">
        {cols.length ? (
          <div className="overflow-x-auto">
            <table className="text-center font-mono text-xs">
              <thead className="text-slate-500">
                <tr>
                  <th className="py-1 pr-3 text-left font-sans">Analyst</th>
                  {cols.map((r) => <th key={r.id} className="px-1 font-normal" title={fmtTime(r.started_at)}>{r.started_at.slice(11, 16)}</th>)}
                </tr>
              </thead>
              <tbody>
                {roles.map((role) => (
                  <tr key={role} className="border-t border-ink-700">
                    <td className="py-1 pr-3 text-left font-sans text-slate-400">{SHORT[role] ?? role}</td>
                    {cols.map((r) => {
                      const p = r.positions[role];
                      return <td key={r.id} className="px-1"><Cell p={p?.final ?? null} before={p?.original ?? null} decision={p?.decision ?? null} /></td>;
                    })}
                  </tr>
                ))}
                <tr className="border-t border-ink-600">
                  <td className="py-1 pr-3 text-left font-sans text-slate-300">Decision</td>
                  {cols.map((r) => (
                    <td key={r.id} className={`px-1 ${DECISION_CLS[r.decision ?? ""] ?? "text-slate-600"}`} title={decisionLabel(r.decision)}>
                      {r.decision ? decisionLabel(r.decision).split(" ").map((w) => w[0]).join("") : "—"}
                    </td>
                  ))}
                </tr>
              </tbody>
            </table>
            <p className="mt-2 text-xs text-slate-500">
              ▲ bullish · ▼ bearish · • neutral · × withdrawn; small number = confidence. A gold ring marks a position changed by the debate.
              Final position shown (after reassessment). Decision: NT no trade, NW neutral/wait, B/S buy/sell, SB/SS strong. Hover for details.
            </p>
          </div>
        ) : <p className="text-slate-500">No runs yet.</p>}
      </Panel>

      <Panel title="Run history" testId="run-history">
        {runs.length ? (
          <div className="overflow-x-auto">
            <table className="w-full text-left text-xs">
              <thead className="text-slate-500">
                <tr className="[&>th]:whitespace-nowrap [&>th]:pr-3"><th className="py-1">Started</th><th>Trigger</th><th>Status</th><th>Min</th><th>Decision</th><th>Claude</th><th>Debate</th><th>Calls</th><th>Cost</th><th>Problems</th></tr>
              </thead>
              <tbody className="text-slate-300 [&_td]:pr-3 [&_td:not(:last-child)]:whitespace-nowrap">
                {runs.map((r) => (
                  <tr key={r.id} className="border-t border-ink-700 align-top">
                    <td className="py-1 font-mono">{fmtTime(r.started_at)}</td>
                    <td>{r.trigger}</td>
                    <td className={r.status === "completed" ? "" : "text-gold-400"}>{r.status}</td>
                    <td className="font-mono">{r.minutes ?? "—"}</td>
                    <td className={DECISION_CLS[r.decision ?? ""] ?? ""}>
                      {decisionLabel(r.decision)}{r.pre_veto_decision && r.pre_veto_decision !== r.decision ? ` (proposed ${decisionLabel(r.pre_veto_decision)})` : ""}
                    </td>
                    <td>{r.judge_direction ? `${r.judge_direction} ${r.judge_confidence}%` : "—"}</td>
                    <td>{r.debate.held ? `${r.debate.rounds} rounds · ${r.debate.messages} msgs` : "none"}</td>
                    <td className="font-mono">{r.usage.calls}</td>
                    <td className="font-mono">${r.usage.cost_usd.toFixed(3)}</td>
                    <td><Problems r={r} /></td>
                  </tr>
                ))}
              </tbody>
            </table>
            <p className="mt-1 text-xs text-slate-500">Runs from before Phase 4 have no decision or debate. Costs are estimates from the model price list.</p>
          </div>
        ) : <p className="text-slate-500">No runs yet.</p>}
      </Panel>
    </div>
  );
}
