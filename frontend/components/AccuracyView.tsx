"use client";
import { Panel, Row } from "@/components/ui";
import { horizonLabel } from "@/lib/horizon";
import { fmtTime } from "@/lib/time";
import type { AccStats, Accuracy } from "@/lib/types";
import { useApi } from "@/lib/useApi";

const ROLE: Record<string, string> = {
  technical: "Technical", fundamental: "Fundamental", news: "News", sentiment: "Sentiment", quant: "Quant",
  liquidity: "Liquidity", intermarket: "Intermarket",
};
const WHO: Record<string, string> = { judge: "Claude", team: "Team proposal" };
const pct = (s: { hit_rate_pct: number | null; scored: number }) => (s.hit_rate_pct == null ? "—" : `${s.hit_rate_pct}%`);
const dirSym = (d: string) => (d === "bullish" ? "▲ bullish" : d === "bearish" ? "▼ bearish" : "• neutral");

function Tile({ label, s, note }: { label: string; s: AccStats; note?: string }) {
  return (
    <div className="rounded border border-ink-700 bg-ink-850 p-3">
      <div className="text-xs text-slate-500">{label}</div>
      <div className="mt-1 font-mono text-lg">{pct(s)}</div>
      <div className="text-[11px] text-slate-500">{s.scored ? `${s.hits} right of ${s.scored} checked` : "none checked yet"}{note ? ` · ${note}` : ""}</div>
    </div>
  );
}

/** Judgements checked against the market at the end of their horizon. */
export function AccuracyView() {
  const a = useApi<Accuracy>("predictions/XAUUSD/accuracy", 120_000);
  if (!a.data) return <Panel title="Prediction accuracy"><p className="text-slate-500">{a.loading ? "Loading…" : `Unavailable (${a.error})`}</p></Panel>;
  const { claude, team, analysts, pending, recent, min_outcomes_for_weights: min } = a.data;
  const roles = Object.keys(analysts);

  return (
    <div className="space-y-4" data-testid="accuracy">
      <div>
        <h2 className="text-base font-semibold">Prediction accuracy</h2>
        <p className="text-sm text-slate-400">
          Every judgement states a horizon (4 hours, 1 day, 3 days or 1 week). When it ends, the call is checked against the real price.
          A move smaller than half the average hourly range counts as no move: bullish is right only on a real rise, bearish on a real
          fall, neutral only if the price stayed in that band. Results are stored once and never changed.
        </p>
      </div>

      <div className="grid grid-cols-2 gap-3 md:grid-cols-4" data-testid="accuracy-tiles">
        <Tile label="Claude's verdicts" s={claude} />
        <Tile label="Team proposals" s={team} />
        <Tile label="Approved proposals" s={team.approved} note={team.approved.scored ? `target first ${team.approved.path.target}, stop first ${team.approved.path.stop}` : undefined} />
        <Tile label="Vetoed or blocked proposals" s={team.vetoed_or_blocked} note="lower means the vetoes helped" />
      </div>
      <p className="text-xs text-slate-500" data-testid="accuracy-pending">
        {pending.count} judgement(s) waiting for their horizon to end.
        {pending.next[0] ? ` Next check: ${WHO[pending.next[0].kind] ?? pending.next[0].kind} ${pending.next[0].direction}, ${horizonLabel(pending.next[0].horizon)}, at ${fmtTime(pending.next[0].check_at)}.` : ""}
        {" "}NO TRADE states no direction and is not scored.
      </p>

      <div className="grid gap-4 lg:grid-cols-2">
        <Panel title="Analysts (final view per run)" testId="accuracy-analysts">
          {roles.length ? (
            <table className="w-full text-left text-xs">
              <thead className="text-slate-500"><tr className="[&>th]:pr-3"><th className="py-1">Analyst</th><th>Checked</th><th>Right</th><th>Brier</th><th>Counts in the vote</th></tr></thead>
              <tbody className="text-slate-300">
                {roles.map((r) => {
                  const s = analysts[r];
                  return (
                    <tr key={r} className="border-t border-ink-700 [&>td]:pr-3">
                      <td className="py-1">{ROLE[r] ?? r}</td>
                      <td className="font-mono">{s.scored}</td>
                      <td className="font-mono">{pct(s)}</td>
                      <td className="font-mono">{s.brier ?? "—"}</td>
                      <td>{s.weights_use_record ? <span className="text-bull">yes</span> : <span className="text-slate-500">not yet ({s.scored}/{min})</span>}</td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          ) : <p className="text-slate-500">No analyst view has reached the end of its horizon yet.</p>}
          <p className="mt-2 text-xs text-slate-500">
            Once an analyst has {min} checked views, its record changes its vote weight (accuracy, and calibration from the Brier score: 0 is
            perfect, 0.25 is a coin toss at 50% confidence). Until then every analyst weighs the same.
          </p>
        </Panel>
        <Panel title="Claude: confidence vs. how often right" testId="accuracy-calibration">
          {claude.scored ? (
            <>
              {(claude.calibration ?? []).filter((b) => b.n).map((b) => (
                <Row key={b.range} k={`said ${b.range}%`} v={`right ${b.hit_rate_pct}% of ${b.n}`} />
              ))}
              <Row k="Brier score" v={claude.brier ?? "—"} />
              {Object.entries(claude.by_horizon).map(([h, v]) => <Row key={h} k={`horizon ${horizonLabel(h)}`} v={`${v.hit_rate_pct}% of ${v.n}`} />)}
              <p className="mt-1 text-xs text-slate-500">Well calibrated means calls made at 70% are right about 70% of the time.</p>
            </>
          ) : <p className="text-slate-500">No verdict has reached the end of its horizon yet.</p>}
        </Panel>
      </div>

      <Panel title="Recent checks" testId="accuracy-recent">
        {recent.length ? (
          <div className="overflow-x-auto">
            <table className="w-full text-left text-xs">
              <thead className="text-slate-500">
                <tr className="[&>th]:whitespace-nowrap [&>th]:pr-3"><th className="py-1">Checked at</th><th>Who</th><th>Call</th><th>Horizon</th><th>Price then → at check</th><th>Move (no-move band)</th><th>Result</th></tr>
              </thead>
              <tbody className="text-slate-300 [&_td]:pr-3 [&_td:not(:last-child)]:whitespace-nowrap">
                {recent.map((o) => (
                  <tr key={o.id} className="border-t border-ink-700 align-top">
                    <td className="py-1 font-mono">{fmtTime(o.check_at)}</td>
                    <td>{o.kind === "analyst" ? `${ROLE[o.role ?? ""] ?? o.role}${o.stage === "revised" ? " (revised)" : ""}` : WHO[o.kind]}{o.kind === "team" ? (o.approved ? " · approved" : " · vetoed/blocked") : ""}</td>
                    <td>{dirSym(o.direction)}{o.confidence != null ? ` ${o.confidence}%` : ""}</td>
                    <td>{horizonLabel(o.horizon)}</td>
                    <td className="font-mono">{o.ref_price == null ? "—" : `${o.ref_price.toFixed(2)} → ${o.outcome_price?.toFixed(2)}`}</td>
                    <td className="font-mono">{o.move == null ? "—" : `${o.move > 0 ? "+" : ""}${o.move.toFixed(2)} (±${o.band?.toFixed(2)})`}</td>
                    <td>
                      {o.status === "unscorable" ? <span className="text-slate-500">not checked: {o.reason}</span>
                        : o.correct ? <span className="text-bull">✓ right</span> : <span className="text-bear">✗ wrong</span>}
                      {o.kind === "team" && o.approved === false && o.correct === false ? <span className="text-bull"> · the veto was right</span> : null}
                      {o.path_hit && o.path_hit !== "neither" ? <span className="text-slate-500"> · {o.path_hit} reached first</span> : null}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ) : <p className="text-slate-500">No judgement has reached the end of its horizon yet. The first checks appear 4 hours to 1 week after a run, depending on the horizon chosen.</p>}
      </Panel>
    </div>
  );
}
