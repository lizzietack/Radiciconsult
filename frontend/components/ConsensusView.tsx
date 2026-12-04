"use client";
import { horizonWithCheck } from "@/lib/horizon";
import { Panel, Row } from "@/components/ui";
import { fmtTime } from "@/lib/time";
import type { Consensus, ConsensusHistoryItem, ConsensusLatest, Verification } from "@/lib/types";
import { useApi } from "@/lib/useApi";

const DECISION_CLS: Record<string, string> = {
  STRONG_BUY: "text-bull", BUY: "text-bull", STRONG_SELL: "text-bear", SELL: "text-bear",
  NEUTRAL_WAIT: "text-slate-300", NO_TRADE: "text-gold-400",
};
const label = (d: string | null | undefined) => (d ? d.replaceAll("_", " ") : "—");
const num = (x: number | null | undefined, d = 2) => (x == null ? "—" : x.toFixed(d));

/** Weighted vote share. Bullish | neutral | bearish, so the green and red never touch; every segment is
 * also named in the legend, so colour is never the only cue. */
export function VoteShareBar({ c }: { c: Consensus }) {
  const parts = [
    { key: "bullish", pct: c.bullish_pct, fill: "#16a34a" },
    { key: "neutral", pct: c.neutral_pct, fill: "#475569" },
    { key: "bearish", pct: c.bearish_pct, fill: "#dc2626" },
  ];
  return (
    <div data-testid="vote-share">
      <div className="flex h-3 w-full gap-[2px] overflow-hidden rounded bg-ink-800" role="img"
        aria-label={parts.map((p) => `${p.key} ${p.pct.toFixed(0)}%`).join(", ")}>
        {parts.filter((p) => p.pct > 0).map((p) => (
          <div key={p.key} title={`${p.key}: ${p.pct.toFixed(1)}% of the weight`} style={{ width: `${p.pct}%`, background: p.fill }}
            className="h-full first:rounded-l last:rounded-r" />
        ))}
      </div>
      <div className="mt-1 flex justify-between text-xs text-slate-300">
        {parts.map((p) => (
          <span key={p.key} className="flex items-center gap-1">
            <span className="inline-block h-2 w-2 rounded-sm" style={{ background: p.fill }} />
            {p.key} {p.pct.toFixed(0)}%
          </span>
        ))}
      </div>
    </div>
  );
}

function Verify({ id }: { id: string }) {
  const v = useApi<Verification>(`consensus/verify/${id}`, 300_000);
  if (!v.data) return <span className="text-slate-500">{v.loading ? "checking…" : "unavailable"}</span>;
  return v.data.reproducible
    ? <span className="text-bull">✓ recomputed from stored inputs: identical</span>
    : <span className="text-bear">✗ differs: {v.data.differences.join(", ")}</span>;
}

export function ConsensusView() {
  const a = useApi<ConsensusLatest>("consensus/XAUUSD/latest", 30_000);
  const h = useApi<ConsensusHistoryItem[]>("consensus/XAUUSD/history?limit=20", 60_000);
  if (a.loading && !a.data) return <p className="text-slate-500">loading…</p>;
  if (!a.data) return <p className="text-bear">Backend unreachable: {a.error}</p>;
  const { consensus: c, run } = a.data;
  const strat = run?.reports.find((r) => r.role === "strategist");
  const riskRep = run?.reports.find((r) => r.role === "risk");
  const plan = c?.trade_plan;
  // What each analyst did after the debate: "maintain" → maintained, "revise" → revised, "withdraw" → withdrew.
  const VERB: Record<string, string> = { maintain: "maintained", revise: "revised", withdraw: "withdrew" };
  const afterDebate = Object.fromEntries((run?.revised ?? []).map((r) => [r.role, VERB[r.extra.decision] ?? r.extra.decision]));
  return (
    <div className="space-y-4">
      <div>
        <h1 className="text-lg font-semibold">Consensus Centre · XAUUSD</h1>
        <p className="text-sm text-slate-400">
          Claude decides the direction; the weighted team vote grades it and cross-checks it; fixed rules can force
          no trade; and the Risk Officer&apos;s veto blocks any proposal that breaks the risk limits. Every number below can be
          recomputed from what was stored.
        </p>
      </div>
      {!c ? (
        <Panel title="Decision" testId="no-consensus"><p className="text-slate-500">No decision yet. One is made at the end of every analyst run; runs from before the Phase 4 update have none, so the first appears after the next run.</p></Panel>
      ) : (
        <>
          <div className="grid gap-4 lg:grid-cols-3">
            <Panel title="Decision" testId="decision">
              <p className={`text-2xl font-semibold ${DECISION_CLS[c.decision] ?? ""}`}>{label(c.decision)}</p>
              {c.pre_veto_decision !== c.decision && (
                <p className="text-sm text-gold-400">Proposed {label(c.pre_veto_decision)}, vetoed by the risk rules.</p>
              )}
              <Row k="Claude" v={c.judge_direction ? `${c.judge_direction} · ${c.judge_confidence}%` : "unavailable"} />
              <Row k="weighted vote" v={label(c.vote_decision)} />
              <Row k="risk review" v={<span className={c.risk_status === "approved" ? "text-bull" : c.risk_status === "vetoed" ? "text-bear" : ""}>{c.risk_status.replaceAll("_", " ")}</span>} />
              <Row k="paper-trade opportunity" v={c.approved ? <span className="text-bull">approved</span> : "none"} />
              <Row k="decided" v={fmtTime(c.created_at)} />
              <p className="mt-2 text-xs"><Verify id={c.id} /></p>
            </Panel>

            <Panel title="Weighted voting" testId="weighted-voting">
              <VoteShareBar c={c} />
              <div className="mt-2">
                <Row k="weighted score (-1 to +1)" v={num(c.weighted_score)} />
                <Row k="weighted confidence" v={c.weighted_confidence == null ? "—" : `${c.weighted_confidence.toFixed(0)}%`} />
                <Row k="disagreement (0 to 1)" v={num(c.disagreement)} />
                <Row k="votes" v={`${c.voters} valid · ${c.withdrawn} withdrawn`} />
              </div>
              <p className="mt-1 text-xs text-slate-500">Confidence is each analyst&apos;s own strength of evidence, not a probability of winning.</p>
            </Panel>

            <Panel title="Proposed trading plan" testId="trade-plan">
              {plan ? (
                <>
                  <p className={`font-semibold ${c.approved ? "text-bull" : "text-bear"}`}>
                    {plan.side.toUpperCase()} · {c.approved ? "approved for paper trading" : "vetoed: not an approved opportunity"}
                  </p>
                  <Row k="entry" v={num(plan.entry)} />
                  <Row k="stop" v={num(plan.stop)} />
                  <Row k="target" v={num(plan.target)} />
                  <Row k="reward:risk" v={num(plan.reward_risk)} />
                  <Row k="size (paper)" v={plan.position_oz == null ? "—" : `${plan.position_oz.toFixed(2)} oz · risk $${num(plan.risk_usd, 0)}`} />
                  {plan.invalidation && <Row k="wrong if" v={<span className="font-sans">{plan.invalidation}</span>} />}
                  {plan.horizon && <Row k="horizon" v={<span className="font-sans">{horizonWithCheck(plan.horizon, c.created_at)}</span>} />}
                </>
              ) : <p className="text-slate-500">No trade proposed: the decision is {label(c.decision)}.</p>}
            </Panel>
          </div>

          <div className="grid gap-4 lg:grid-cols-2">
            <Panel title="Risk assessment" testId="risk-assessment">
              {c.veto_reasons.map((v, i) => <p key={`v${i}`} className="text-sm text-bear">⛔ Veto: {v}</p>)}
              {c.no_trade_reasons.map((v, i) => <p key={`n${i}`} className="text-sm text-gold-400">⚠ No trade: {v}</p>)}
              {!c.veto_reasons.length && !c.no_trade_reasons.length && (
                <p className="text-sm text-slate-300">
                  {c.risk_status === "not_applicable"
                    ? `No trade was proposed (the decision is ${label(c.decision)}), so the risk veto had nothing to review.`
                    : "No veto or no-trade rule triggered."}
                </p>
              )}
              {riskRep?.status === "ok" && <p className="mt-2 text-sm text-slate-300"><b className="text-slate-400">Risk Officer&apos;s view ({riskRep.extra.assessment}):</b> {riskRep.summary}</p>}
              {c.config && (
                <p className="mt-2 text-xs text-slate-500">
                  Rules: min reward:risk {c.config.min_rr}, event blackout {c.config.event_blackout_hours} h, data quality ≥ {c.config.min_data_quality},
                  ≥ {c.config.min_voters} votes, disagreement ≤ {c.config.max_disagreement}.
                </p>
              )}
            </Panel>
            <Panel title="How the decision was reached" testId="reasoning">
              <ol className="list-decimal space-y-1 pl-4 text-sm text-slate-300">{c.reasoning.map((r, i) => <li key={i}>{r}</li>)}</ol>
              {strat?.status === "ok" && (
                <div className="mt-2 space-y-1 text-xs text-slate-400">
                  <b>Disagreements named by the Chief Strategist:</b>
                  {(strat.extra.disagreements ?? []).map((d: any, i: number) => <p key={i}>{d.roles.join(" vs ")}: {d.topic}</p>)}
                  {!(strat.extra.disagreements ?? []).length && <p>none</p>}
                </div>
              )}
            </Panel>
          </div>

          <Panel title="Votes and weights" testId="votes">
            <div className="overflow-x-auto">
              <table className="w-full text-left text-xs">
                <thead className="text-slate-500">
                  <tr><th className="py-1">Analyst</th><th>Before debate</th><th>Final</th><th>Conf.</th><th>Accuracy</th><th>Calibration</th><th>Evidence</th><th>Freshness</th><th>Timeframe</th><th>Weight</th><th>Shared facts</th></tr>
                </thead>
                <tbody className="font-mono text-slate-300">
                  {c.votes.map((v) => {
                    const k = v.components;
                    return (
                      <tr key={v.role} className="border-t border-ink-700">
                        <td className="py-1 font-sans">{v.role}</td>
                        <td>{v.original_direction}</td>
                        <td>{v.direction}{v.stage === "revised" ? ` (${afterDebate[v.role] ?? "reassessed"})` : ""}</td>
                        <td>{v.confidence ?? "—"}</td>
                        {k.excluded ? <td colSpan={7} className="font-sans text-slate-500">not counted: {k.excluded}</td> : (
                          <>
                            <td>{num(k.accuracy)}{k.outcomes_recorded === 0 ? "*" : ""}</td><td>{num(k.calibration)}</td>
                            <td>{num(k.evidence)}</td><td>{num(k.freshness)}</td><td>{num(k.timeframe)}</td>
                            <td>{num(v.weight, 3)}</td><td className="font-sans">{(k.shared_facts ?? []).length || "—"}</td>
                          </>
                        )}
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
            <p className="mt-1 text-xs text-slate-500">
              * No prediction outcomes recorded yet, so every analyst starts at the same neutral accuracy (Phase 7 adds scoring).
              A fact cited by several analysts counts once in total, not once per analyst.
            </p>
          </Panel>
        </>
      )}

      <Panel title="Consensus changes" testId="history">
        {h.data?.length ? (
          <table className="w-full text-left text-xs">
            <thead className="text-slate-500"><tr><th className="py-1">Time</th><th>Decision</th><th>Proposed</th><th>Claude</th><th>Score</th><th>Disagreement</th><th>Risk</th></tr></thead>
            <tbody className="text-slate-300">
              {h.data.map((x) => (
                <tr key={x.id} className="border-t border-ink-700">
                  <td className="py-1">{fmtTime(x.created_at)}{x.changed && <span className="ml-1 rounded bg-ink-700 px-1 text-[10px] text-gold-400">changed</span>}</td>
                  <td className={DECISION_CLS[x.decision] ?? ""}>{label(x.decision)}</td>
                  <td>{label(x.pre_veto_decision)}</td><td>{x.judge_direction ?? "—"}</td>
                  <td className="font-mono">{num(x.weighted_score)}</td><td className="font-mono">{num(x.disagreement)}</td><td>{x.risk_status.replaceAll("_", " ")}</td>
                </tr>
              ))}
            </tbody>
          </table>
        ) : <p className="text-slate-500">{h.loading ? "loading…" : "No decisions yet."}</p>}
      </Panel>
      <p className="text-xs text-slate-500">Research for paper trading only. Not financial advice.</p>
    </div>
  );
}
