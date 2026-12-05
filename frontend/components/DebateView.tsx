"use client";
import Link from "next/link";
import { MarketPicker } from "@/components/MarketPicker";
import { PageHeader, Panel, Row } from "@/components/ui";
import { useSymbol } from "@/lib/market";
import { fmtTime } from "@/lib/time";
import type { AnalystReport, ConsensusLatest, DebateMessage, RunWithDebate } from "@/lib/types";
import { useApi } from "@/lib/useApi";

const TITLES: Record<string, string> = {
  technical: "Technical Analyst", fundamental: "Fundamental Analyst", news: "News Intelligence Analyst",
  sentiment: "Market Sentiment Analyst", quant: "Quantitative Analyst", liquidity: "Liquidity and Order Flow Analyst",
  intermarket: "Intermarket Analyst", risk: "Risk Management Officer", strategist: "Chief Market Strategist",
};
const BIAS_CLS: Record<string, string> = { bullish: "text-bull", bearish: "text-bear", neutral: "text-slate-300", withdrawn: "text-gold-400" };
const STANCE_CLS: Record<string, string> = {
  challenge: "bg-bear/20 text-bear", rebuttal: "bg-gold-500/20 text-gold-400", concession: "bg-ink-700 text-slate-300", support: "bg-bull/20 text-bull",
};
const title = (r: string) => TITLES[r] ?? r;

function Position({ r }: { r: AnalystReport | undefined }) {
  if (!r) return <span className="text-slate-500">—</span>;
  return <span className={BIAS_CLS[r.bias] ?? ""}>{r.bias}{r.status === "ok" && r.role !== "risk" && r.confidence != null ? ` ${r.confidence}%` : ""}</span>;
}

function Message({ m, facts }: { m: DebateMessage; facts: Record<string, string> }) {
  return (
    <li data-testid="debate-message" className="rounded-md border border-ink-700 bg-ink-900 p-3 text-sm">
      <div className="flex flex-wrap items-baseline gap-2">
        <b className="text-slate-200">{title(m.speaker_role)}</b>
        <span className="text-slate-500">→ {title(m.target_role)}</span>
        <span className={`rounded px-1.5 text-[11px] uppercase ${STANCE_CLS[m.stance] ?? ""}`}>{m.stance}</span>
        <span className="ml-auto text-[11px] text-slate-500">round {m.round} · {fmtTime(m.created_at)}</span>
      </div>
      <p className="mt-1 text-slate-300">{m.claim}</p>
      <ul className="mt-1 space-y-0.5 text-xs text-slate-400">
        {m.evidence_ids.map((id) => (
          <li key={id}><span className="font-mono text-[11px] text-slate-500">[{id}]</span> {facts[id] ?? ""}</li>
        ))}
      </ul>
    </li>
  );
}

function Transcript({ run }: { run: RunWithDebate }) {
  // The run detail carries the evidence catalogue, so each cited id can be shown with its statement.
  const detail = useApi<RunWithDebate & { evidence?: { facts: { id: string; statement: string }[] } }>(`analysis/runs/${run.id}`, 300_000);
  const facts = Object.fromEntries((detail.data?.evidence?.facts ?? []).map((f) => [f.id, f.statement]));
  const rounds = Array.from(new Set(run.debate_messages.map((m) => m.round)));
  return (
    <div className="space-y-3">
      {rounds.map((n) => (
        <div key={n}>
          <h3 className="mb-1 text-xs uppercase tracking-wide text-slate-500">Round {n}</h3>
          <ol className="space-y-2">{run.debate_messages.filter((m) => m.round === n).map((m) => <Message key={m.seq} m={m} facts={facts} />)}</ol>
        </div>
      ))}
    </div>
  );
}

export function DebateView() {
  const sym = useSymbol();
  const a = useApi<ConsensusLatest>(`consensus/${sym}/latest`, 30_000);
  if (a.loading && !a.data) return <p className="text-slate-500">loading…</p>;
  if (!a.data) return <p className="text-bear">Backend unreachable: {a.error}</p>;
  const run = a.data.run;
  const c = a.data.consensus;
  const d = run?.debate ?? {};
  const original = Object.fromEntries((run?.reports ?? []).map((r) => [r.role, r]));
  const revised = Object.fromEntries((run?.revised ?? []).map((r) => [r.role, r]));
  const failed = (d.turns ?? []).filter((t) => !t.ok);
  const skipped = (d.reassessment ?? []).filter((r) => !r.ok);
  return (
    <div className="space-y-4">
      <PageHeader title={`Debate Room · ${sym}`} actions={<MarketPicker symbol={sym} />}>
        When the analysts disagree, they challenge one another with specific evidence, answer the challenges, and then each
        one maintains, revises or withdraws its view. Original reports are kept unchanged beside the revisions.
      </PageHeader>
      {!run ? (
        <Panel title="Debate" testId="no-debate"><p className="text-slate-500">No debated run yet. Runs from before the Phase 4 update had no debate or decision; the next run (scheduled, or the live test) will appear here.</p></Panel>
      ) : (
        <>
          <div className="grid gap-4 lg:grid-cols-3">
            <Panel title="This debate" testId="debate-summary">
              <Row k="run started" v={fmtTime(run.started_at)} />
              <Row k="held" v={d.held ? "yes" : "no"} />
              <p className="text-sm text-slate-300">{d.reason ?? "—"}</p>
              {d.held && (
                <>
                  <Row k="rounds" v={d.rounds ?? 0} />
                  <Row k="messages" v={run.debate_messages.length} />
                  <Row k="ended because" v={<span className="font-sans">{d.stopped_because ?? "—"}</span>} />
                  {d.tokens != null && <Row k="tokens used" v={d.tokens.toLocaleString()} />}
                </>
              )}
              {failed.map((t, i) => <p key={i} className="text-xs text-gold-400">{title(t.role)} (round {t.round}) did not answer: {t.error}</p>)}
            </Panel>
            <Panel title="Positions: before → after" testId="positions">
              {Object.keys(TITLES).filter((k) => k !== "strategist").map((k) => (
                <div key={k} className="flex justify-between gap-2 py-0.5 text-sm">
                  <span className="text-slate-400">{title(k)}</span>
                  <span className="font-mono text-xs">
                    <Position r={original[k]} />
                    {revised[k] && <> → <Position r={revised[k]} /> <span className="text-slate-500">({revised[k].extra.decision})</span></>}
                    {!revised[k] && skipped.some((r) => r.role === k) && <span className="text-gold-400"> (not reassessed)</span>}
                  </span>
                </div>
              ))}
            </Panel>
            <Panel title="Final vote" testId="final-vote">
              {c ? (
                <>
                  <Row k="decision" v={c.decision.replaceAll("_", " ")} />
                  <Row k="bullish / neutral / bearish" v={`${c.bullish_pct.toFixed(0)}% / ${c.neutral_pct.toFixed(0)}% / ${c.bearish_pct.toFixed(0)}%`} />
                  <Row k="disagreement" v={c.disagreement == null ? "—" : c.disagreement.toFixed(2)} />
                  <Link href="/consensus" className="mt-2 inline-block text-xs text-gold-400 hover:underline">Open the Consensus Centre →</Link>
                </>
              ) : <p className="text-slate-500">{run.finished_at ? "No decision stored for this run." : "Run in progress."}</p>}
            </Panel>
          </div>

          {run.debate_messages.length > 0 && (
            <Panel title="Conversation" testId="transcript"><Transcript run={run} /></Panel>
          )}

          {(run.revised.length > 0 || skipped.length > 0) && (
            <Panel title="Reassessment" testId="reassessment">
              <ul className="space-y-2 text-sm">
                {run.revised.map((r) => (
                  <li key={r.id}>
                    <b className="text-slate-200">{title(r.role)}</b>{" "}
                    <span className="text-slate-500">{r.extra.decision}:</span> <span className="text-slate-300">{r.extra.change_reason}</span>
                  </li>
                ))}
                {skipped.map((r) => (
                  <li key={r.role}>
                    <b className="text-slate-200">{title(r.role)}</b>{" "}
                    <span className="text-gold-400">did not reassess, so its original view stands: {r.error}</span>
                  </li>
                ))}
              </ul>
            </Panel>
          )}
        </>
      )}
      <p className="text-xs text-slate-500">Research for paper trading only. Not financial advice.</p>
    </div>
  );
}
