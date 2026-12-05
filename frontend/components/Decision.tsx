import Link from "next/link";
import { Row } from "@/components/ui";
import { fmtTime } from "@/lib/time";
import { fmtPx } from "@/lib/instrument";
import type { Consensus } from "@/lib/types";

export const DECISION_CLS: Record<string, string> = {
  STRONG_BUY: "text-bull", BUY: "text-bull", STRONG_SELL: "text-bear", SELL: "text-bear",
  NEUTRAL_WAIT: "text-slate-300", NO_TRADE: "text-gold-400",
};
export const decisionLabel = (d: string | null | undefined) => (d ? d.replaceAll("_", " ") : "—");

/** The latest team decision in a few lines, for the Overview and Gold Intelligence pages. */
export function DecisionSummary({ c }: { c: Consensus | null }) {
  if (!c) return <p className="text-slate-500">No decision yet. One is made at the end of every analyst run.</p>;
  const reasons = [...c.veto_reasons.map((r) => `Veto: ${r}`), ...c.no_trade_reasons.map((r) => `No trade: ${r}`)];
  const p = c.trade_plan;
  return (
    <div data-testid="decision-summary">
      <p className={`text-xl font-semibold ${DECISION_CLS[c.decision] ?? ""}`}>{decisionLabel(c.decision)}</p>
      {c.pre_veto_decision !== c.decision && (
        <p className="text-xs text-gold-400">Proposed {decisionLabel(c.pre_veto_decision)}, blocked by the rules.</p>
      )}
      <Row k="Claude" v={c.judge_direction ? `${c.judge_direction} · ${c.judge_confidence}%` : "unavailable"} />
      <Row k="weighted vote" v={`${decisionLabel(c.vote_decision)} (${c.weighted_score == null ? "—" : c.weighted_score.toFixed(2)})`} />
      {p && <Row k={`plan (${p.side})`} v={`${fmtPx(c.instrument, p.entry)} · stop ${fmtPx(c.instrument, p.stop)}${p.target != null ? ` · target ${fmtPx(c.instrument, p.target)}` : ""}`} />}
      <Row k="decided" v={fmtTime(c.created_at)} />
      {reasons.slice(0, 3).map((r, i) => <p key={i} className="mt-1 text-xs text-gold-400">{r}</p>)}
      <Link href={c.instrument === "XAUUSD" ? "/consensus" : `/consensus?symbol=${c.instrument}`} className="mt-2 inline-block text-xs text-gold-400 hover:underline">Consensus Centre →</Link>
    </div>
  );
}
