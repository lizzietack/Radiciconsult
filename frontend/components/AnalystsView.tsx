"use client";
import { horizonLabel } from "@/lib/horizon";
import { useState } from "react";
import { JudgeCard } from "@/components/JudgeCard";
import { MarketPicker } from "@/components/MarketPicker";
import { MonitorView } from "@/components/MonitorView";
import { PageHeader, Panel, Row } from "@/components/ui";
import { fmtPx, fmtQty, unitFor } from "@/lib/instrument";
import { useSymbol } from "@/lib/market";
import { fmtTime } from "@/lib/time";
import type { AnalysisLatest, AnalystReport, Cite, JudgeLatest } from "@/lib/types";
import { useApi } from "@/lib/useApi";

const BIAS_CLS: Record<string, string> = {
  bullish: "text-bull", bearish: "text-bear", neutral: "text-slate-300", withdrawn: "text-gold-400",
};

function Evidence({ title, items }: { title: string; items: Cite[] }) {
  if (!items.length) return null;
  return (
    <div>
      <b className="text-slate-400">{title}</b>
      <ul className="mt-1 space-y-1">
        {items.map((c) => (
          <li key={c.evidence_id} className="text-slate-300">
            <span className="font-mono text-[11px] text-slate-500">[{c.evidence_id}]</span> {c.statement}
            {c.is_estimate && <span className="ml-1 rounded bg-ink-700 px-1 text-[10px] text-gold-400">estimate</span>}
            <div className="text-slate-500">{c.why}</div>
          </li>
        ))}
      </ul>
    </div>
  );
}

function ReportCard({ r, title, sym }: { r: AnalystReport; title: string; sym: string }) {
  const [open, setOpen] = useState(false);
  const ok = r.status === "ok";
  return (
    <div data-testid={`report-${r.role}`} className="rounded-md border border-ink-700 bg-ink-900 p-3 text-sm">
      <div className="flex items-baseline justify-between gap-2">
        <h3 className="font-semibold text-slate-200">{title}</h3>
        <span className={`font-mono text-xs uppercase ${BIAS_CLS[r.bias] ?? ""}`}>
          {r.bias}{ok && r.confidence !== null && r.role !== "risk" ? ` · ${r.confidence}%` : ""}
        </span>
      </div>
      <p className={`mt-1 ${ok ? "text-slate-300" : "text-gold-400"}`}>{r.summary}</p>
      {r.role === "risk" && r.extra?.assessment && <Row k="assessment" v={r.extra.assessment} />}
      {r.role === "strategist" && ok && (
        <div className="mt-2 space-y-1 text-xs">
          <Row k="consensus" v={r.extra.consensus_strength} />
          {(r.extra.disagreements ?? []).map((d: any, i: number) => (
            <p key={i} className="text-slate-300"><b className="text-slate-400">Disagreement:</b> {d.roles.join(" vs ")}: {d.topic}</p>
          ))}
          {(r.extra.challenges ?? []).map((c: any, i: number) => (
            <p key={i} className="text-slate-300"><b className="text-slate-400">Challenge to {c.role}:</b> {c.issue}</p>
          ))}
        </div>
      )}
      <div className="mt-2 flex flex-wrap gap-x-3 text-xs text-slate-500">
        {r.timeframe && <span>{r.timeframe}</span>}
        {r.horizon && <span>horizon {horizonLabel(r.horizon)}</span>}
        <span>{r.served_model ?? r.model_id ?? "no model"}</span>
        {r.attempts > 1 && <span>{r.attempts} attempts</span>}
      </div>
      {ok && r.role !== "strategist" && (
        <button onClick={() => setOpen(!open)} className="mt-2 text-xs text-gold-400 hover:underline">
          {open ? "Hide evidence" : `Evidence (${r.supporting_evidence.length} for, ${r.opposing_evidence.length} against)`}
        </button>
      )}
      {open && (
        <div className="mt-2 space-y-2 text-xs">
          <Evidence title="Supporting" items={r.supporting_evidence} />
          <Evidence title="Opposing" items={r.opposing_evidence} />
          {r.key_levels.length > 0 && <Row k="levels" v={r.key_levels.map((l) => `${l.kind} ${fmtPx(sym, l.price)}`).join(", ")} />}
          {r.invalidation && <Row k="wrong if" v={<span className="font-sans">{r.invalidation}</span>} />}
          {r.hypotheses.length > 0 && <div><b className="text-slate-400">Hypotheses (not facts)</b><ul className="list-disc pl-4">{r.hypotheses.map((h, i) => <li key={i}>{h}</li>)}</ul></div>}
        </div>
      )}
      {!ok && r.error && <p className="mt-1 break-words text-xs text-slate-500">{r.error}</p>}
    </div>
  );
}

export function AnalystsView() {
  const sym = useSymbol();
  const a = useApi<AnalysisLatest>(`analysis/${sym}/latest`, 30_000);
  const judge = useApi<JudgeLatest>(`judge/${sym}/latest`, 60_000);
  if (a.loading && !a.data) return <p className="text-slate-500">loading…</p>;
  if (!a.data) return <p className="text-bear">Backend unreachable: {a.error}</p>;
  const { team, run } = a.data;
  const titles = Object.fromEntries(team.roles.map((r) => [r.role, r.title]));
  const risk = run?.risk ?? {};
  return (
    <div className="space-y-4">
      <PageHeader title={`AI Analyst Team · ${sym}`} actions={<MarketPicker symbol={sym} />}>
        Seven specialists analyse the same verified data independently, the Risk Officer reviews them, the Chief
        Strategist reports where they disagree. Disagreements go to the Debate Room; the decision is in the Consensus Centre.
      </PageHeader>

      {!team.enabled && <p className="text-gold-400">The analyst team is turned off (ANALYST_TEAM_ENABLED=false).</p>}
      {team.roles.some((r) => !r.usable) && (
        <p className="text-gold-400">{team.roles.filter((r) => !r.usable).map((r) => `${r.title}: ${r.problem}`).join("; ")}</p>
      )}

      {!run ? (
        <Panel title="Latest run" testId="no-run">
          <p className="text-slate-500">
            No analyst run yet. {sym !== "XAUUSD" ? "Markets other than gold run on request: use Run analysis on the Markets page." : team.interval_minutes > 0 ? `Runs every ${team.interval_minutes} min while the market is open.` : "Runs on request only."}
          </p>
        </Panel>
      ) : (
        <>
          <div className="grid gap-4 lg:grid-cols-3">
            <Panel title="Latest run" testId="run-summary">
              <Row k="status" v={run.status} />
              <Row k="started" v={fmtTime(run.started_at)} />
              <Row k="finished" v={run.finished_at ? fmtTime(run.finished_at) : "running…"} />
              <Row k="tally" v={run.tally?.counts ? Object.entries(run.tally.counts).map(([k, v]) => `${k} ${v}`).join(" · ") : "—"} />
              <Row k="facts available" v={run.evidence_count} />
              <Row k="model calls" v={`${run.usage.calls} (${run.usage.failures} failed)`} />
              <Row k="model time" v={`${Math.round(run.usage.seconds / 60)} min`} />
              <Row k="est. cost" v={`$${run.usage.est_cost_usd.toFixed(3)}`} />
              {run.error && <p className="text-gold-400">{run.error}</p>}
            </Panel>
            <Panel title="Risk engine (rules, not AI)" testId="risk-engine">
              {risk.price ? (
                <>
                  <Row k="status" v={<span className={risk.risk_status === "within_limits" ? "text-bull" : "text-gold-400"}>{String(risk.risk_status).replaceAll("_", " ")}</span>} />
                  <Row k="stop distance" v={fmtPx(sym, risk.stop_distance)} />
                  <Row k="long R:R" v={risk.long?.rr?.toFixed(2) ?? "n/a"} />
                  <Row k="short R:R" v={risk.short?.rr?.toFixed(2) ?? "n/a"} />
                  <Row k="size (1% risk)" v={`${fmtQty(sym, risk.position_oz)} ${risk.unit ?? unitFor(sym)}`} />
                  <Row k="next high-impact event" v={risk.hours_to_next_high_impact == null ? "none stored" : risk.hours_to_next_high_impact < 0 ? `${(-risk.hours_to_next_high_impact).toFixed(1)} h ago` : `in ${risk.hours_to_next_high_impact.toFixed(1)} h`} />
                  {(risk.veto_conditions ?? []).map((v: string, i: number) => <p key={i} className="text-xs text-gold-400">• {v}</p>)}
                  <p className="mt-1 text-xs text-slate-500">These conditions veto any trade proposal (see the Consensus Centre).</p>
                </>
              ) : <p className="text-slate-500">Not computed for this run.</p>}
            </Panel>
            <Panel title="Final judge (Claude)" testId="team-judge">
              {judge.data ? <JudgeCard data={judge.data} /> : <p className="text-slate-500">{judge.loading ? "loading…" : "unavailable"}</p>}
            </Panel>
          </div>
          <div className="grid gap-3 md:grid-cols-2 xl:grid-cols-3">
            {run.reports.map((r) => <ReportCard key={r.id} r={r} title={titles[r.role] ?? r.role} sym={sym} />)}
          </div>
        </>
      )}
      <h2 className="border-t border-ink-700 pt-4 text-base font-semibold text-white">Monitoring</h2>
      <MonitorView symbol={sym} />
      <p className="text-xs text-slate-500">Research for paper trading only. Not financial advice.</p>
    </div>
  );
}
