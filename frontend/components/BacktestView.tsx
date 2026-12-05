"use client";
import { useEffect, useState } from "react";
import { DECISION_CLS, decisionLabel } from "@/components/Decision";
import { StepChart } from "@/components/PerformanceView";
import { Kpi, PageHeader, Panel, Row } from "@/components/ui";
import { send } from "@/lib/alerts";
import { EXIT_LABEL, pnlCls, usd } from "@/lib/paper";
import { C } from "@/lib/theme";
import { fmtTime } from "@/lib/time";
import type { BtCoverage, BtOverview, BtReport, BtReplayResult, BtRulesResult, BtRun, BtRunSummary, BtSetting } from "@/lib/types";
import { useApi } from "@/lib/useApi";

const day = (iso: string | null | undefined) => (iso ? iso.slice(0, 10) : "");
const pct = (n: number | null | undefined) => (n == null ? "—" : `${n > 0 ? "+" : ""}${n.toFixed(2)}%`);
const arrow = (n: number | null | undefined) => (n == null || n === 0 ? "" : n > 0 ? "▲ " : "▼ ");
const STATUS_CLS: Record<string, string> = { done: "text-bull", failed: "text-bear", running: "text-gold-300", queued: "text-gold-300" };

// ---------- forms ----------

function SettingInput({ s, value, onChange }: { s: BtSetting; value: unknown; onChange: (v: unknown) => void }) {
  const id = `bt-${s.key}`;
  let input: React.ReactNode;
  if (s.kind === "bool") input = <input id={id} type="checkbox" checked={Boolean(value)} onChange={(e) => onChange(e.target.checked)} />;
  else if (s.kind === "choice")
    input = (
      <select id={id} className="field" value={String(value)} onChange={(e) => onChange(e.target.value)}>
        {s.choices.map((c) => <option key={c} value={c}>{c}</option>)}
      </select>
    );
  else
    input = (
      <input id={id} type="number" className="field w-24 text-right font-mono" min={s.min ?? undefined} max={s.max ?? undefined}
        step={s.kind === "int" ? 1 : "any"} value={value == null ? "" : String(value)}
        onChange={(e) => onChange(e.target.value === "" ? null : Number(e.target.value))} />
    );
  return (
    <div className="flex items-center justify-between gap-3 border-b border-ink-800/70 py-1.5 last:border-0">
      <label htmlFor={id} className="min-w-0 text-slate-300" title={s.help}>
        {s.label}
        {s.kind !== "bool" && s.kind !== "choice" && <span className="block text-[11px] text-slate-500">{s.min}–{s.max} {s.unit}</span>}
      </label>
      <span className="flex shrink-0 items-center gap-1">{input}{s.unit && s.kind !== "bool" && <span className="text-xs text-slate-500">{s.unit}</span>}</span>
    </div>
  );
}

function RunForm({ kind, ov, onStarted }: { kind: "rules" | "replay"; ov: BtOverview; onStarted: (id: string) => void }) {
  const { options: o, coverage: c } = ov;
  const specs = kind === "rules" ? o.rules_settings : o.replay_settings;
  const defStart = kind === "rules" ? day(c.rules_earliest_start) : day(c.decisions.first);
  const defEnd = kind === "rules" ? day(c.H1.last) : day(c.decisions.last);
  const [start, setStart] = useState(defStart);
  const [end, setEnd] = useState(defEnd);
  const [signal, setSignal] = useState(o.signals[0]?.key ?? "");
  const [balance, setBalance] = useState<number>(o.starting_balance);
  const [vals, setVals] = useState<Record<string, unknown>>(Object.fromEntries(specs.map((s) => [s.key, s.value])));
  const [msg, setMsg] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  useEffect(() => { if (!start && defStart) setStart(defStart); if (!end && defEnd) setEnd(defEnd); }, [defStart, defEnd, start, end]);

  async function run() {
    setBusy(true);
    setMsg(null);
    try {
      const body: Record<string, unknown> = { kind, start, end, settings: vals };
      if (kind === "rules") Object.assign(body, { signal, starting_balance: balance });
      const r = (await send("backtests", "POST", body)) as BtRunSummary;
      onStarted(r.id);
    } catch (e) {
      setMsg(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="space-y-3" data-testid={`form-${kind}`}>
      <div className="grid grid-cols-2 gap-3">
        <label className="text-xs text-slate-400">From<input type="date" className="field mt-1 block w-full font-mono" value={start} onChange={(e) => setStart(e.target.value)} /></label>
        <label className="text-xs text-slate-400">To<input type="date" className="field mt-1 block w-full font-mono" value={end} onChange={(e) => setEnd(e.target.value)} /></label>
      </div>
      {kind === "rules" && (
        <>
          <label className="block text-xs text-slate-400">
            Signal
            <select className="field mt-1 block w-full" value={signal} onChange={(e) => setSignal(e.target.value)}>
              {o.signals.map((s) => <option key={s.key} value={s.key}>{s.key === "h4_structure" ? "H4 market structure" : "EMA trend"}</option>)}
            </select>
          </label>
          <p className="text-[11px] text-slate-500">{o.signals.find((s) => s.key === signal)?.description}</p>
          <label className="flex items-center justify-between gap-3 text-xs text-slate-400">
            Starting balance
            <input type="number" className="field w-28 text-right font-mono" min={100} value={balance} onChange={(e) => setBalance(Number(e.target.value))} />
          </label>
        </>
      )}
      <div className="rounded-md border border-ink-700 px-3 py-1 text-[13px]">
        {specs.map((s) => <SettingInput key={s.key} s={s} value={vals[s.key]} onChange={(v) => setVals((x) => ({ ...x, [s.key]: v }))} />)}
      </div>
      <p className="text-[11px] text-slate-500">
        Starts from your current settings; changes here apply to this backtest only. Costs come from the Settings page:
        spread ${o.costs.paper_spread_usd}, slippage ${o.costs.paper_slippage_usd}, swap ${o.costs.paper_swap_long_per_oz} long / ${o.costs.paper_swap_short_per_oz} short per oz per night.
      </p>
      <div className="flex items-center gap-3">
        <button type="button" className="btn" disabled={busy || !start || !end} onClick={run}>{busy ? "Starting…" : kind === "rules" ? "Run backtest" : "Run replay"}</button>
        {msg && <p role="alert" className="text-xs text-bear">{msg}</p>}
      </div>
    </div>
  );
}

function History({ c, onLoaded }: { c: BtCoverage; onLoaded: () => void }) {
  const [msg, setMsg] = useState<{ ok: boolean; text: string } | null>(null);
  async function load() {
    setMsg(null);
    try {
      await send("backtests/history", "POST", {});
      setMsg({ ok: true, text: "Requested. The data worker fetches it within a minute; this panel then updates." });
      setTimeout(onLoaded, 8000);
    } catch (e) {
      setMsg({ ok: false, text: e instanceof Error ? e.message : String(e) });
    }
  }
  const range = (r: { first: string | null; last: string | null }) => (r.first ? `${day(r.first)} → ${day(r.last)}` : "none");
  const last = c.history_last;
  return (
    <div data-testid="bt-coverage">
      <Row k="H1 bars" v={`${c.H1.bars.toLocaleString("en-US")} · ${range(c.H1)}`} />
      <Row k="H4 bars" v={`${c.H4.bars.toLocaleString("en-US")} · ${range(c.H4)}`} />
      <Row k="high-impact events" v={`${c.events.count} · ${range(c.events)}`} />
      <Row k="team decisions" v={`${c.decisions.count} · ${range(c.decisions)}`} />
      <Row k="earliest backtest start" v={c.rules_earliest_start ? day(c.rules_earliest_start) : "needs 300 H4 bars"} />
      <div className="mt-3 flex flex-wrap items-center gap-3">
        <button type="button" className="btn" onClick={load}>Load more history</button>
        <span className="text-[11px] text-slate-500">Up to {c.history_bars_per_request.toLocaleString("en-US")} H4 and H1 bars from {c.provider}: 2 API credits, at most every 6 hours.</span>
      </div>
      {last && (
        <p className={`mt-2 text-xs ${last.ok ? "text-slate-400" : "text-bear"}`} data-testid="bt-history-last">
          Last load {fmtTime(last.finished_at)}:{" "}
          {last.ok && last.results ? Object.entries(last.results).map(([tf, r]) => `${tf} ${r.received} received`).join(", ") : `failed (${last.detail ?? last.error})`}
        </p>
      )}
      {msg && <p role="status" className={`mt-2 text-xs ${msg.ok ? "text-bull" : "text-bear"}`}>{msg.text}</p>}
    </div>
  );
}

// ---------- results ----------

function Counts({ title, d }: { title: string; d: Record<string, number> }) {
  const e = Object.entries(d);
  return (
    <div>
      <div className="mb-1 text-[11px] font-semibold uppercase tracking-[0.08em] text-slate-500">{title}</div>
      {e.length ? e.map(([k, v]) => <Row key={k} k={k} v={v} />) : <p className="text-xs text-slate-500">none</p>}
    </div>
  );
}

function Trades({ trades, testId }: { trades: BtReport["trades"]; testId: string }) {
  if (!trades.length) return <p className="text-slate-500">No trade was opened.</p>;
  return (
    <div className="tbl-scroll max-h-[480px] overflow-y-auto">
      <table className="tbl" data-testid={testId}>
        <thead><tr><th>Opened</th><th>Side</th><th>Qty</th><th>Entry</th><th>Exit</th><th>Why</th><th>Net</th><th>R</th><th>Balance</th></tr></thead>
        <tbody>
          {trades.map((t, i) => (
            <tr key={i}>
              <td className="whitespace-nowrap font-mono">{fmtTime(t.opened_at)}</td>
              <td className={t.side === "long" ? "text-bull" : "text-bear"}>{t.side === "long" ? "▲ long" : "▼ short"}</td>
              <td className="font-mono">{t.qty.toFixed(2)}</td>
              <td className="font-mono">{t.entry_price.toFixed(2)}</td>
              <td className="font-mono">{t.exit_price?.toFixed(2) ?? "—"}</td>
              <td className="whitespace-nowrap">{EXIT_LABEL[t.exit_reason] ?? t.exit_reason}</td>
              <td className={`font-mono ${pnlCls(t.net_pnl)}`}>{usd(t.net_pnl, true)}</td>
              <td className="font-mono">{t.r_multiple == null ? "—" : t.r_multiple.toFixed(2)}</td>
              <td className="font-mono">{usd(t.balance_after)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function Notes({ warnings, notes }: { warnings: string[]; notes: string[] }) {
  return (
    <div className="space-y-2">
      {warnings.map((w) => <p key={w} className="rounded-md border border-gold-500/40 bg-gold-500/10 px-3 py-2 text-sm text-gold-300">{w}</p>)}
      <ul className="list-disc space-y-0.5 pl-5 text-xs text-slate-400" data-testid="bt-notes">{notes.map((n) => <li key={n}>{n}</li>)}</ul>
    </div>
  );
}

function ReportKpis({ r, testId, compact = false }: { r: BtReport; testId: string; compact?: boolean }) {
  const s = r.summary;
  return (
    <div className={`grid grid-cols-2 gap-3 ${compact ? "" : "md:grid-cols-4"}`} data-testid={testId}>
      <Kpi label="Return" value={`${arrow(r.return_pct)}${pct(r.return_pct)}`} tone={pnlCls(r.return_pct)} sub={`${usd(s.net_pnl, true)} net`} />
      <Kpi label="Closed trades" value={String(s.trades)} sub={s.trades ? `${s.wins} won · ${s.losses} lost` : undefined} />
      <Kpi label="Win rate" value={s.win_rate_pct == null ? "—" : `${s.win_rate_pct}%`} sub={s.profit_factor == null ? "profit factor —" : `profit factor ${s.profit_factor.toFixed(2)}`} />
      <Kpi label="Max drawdown" value={`${r.drawdown.max_pct.toFixed(2)}%`} sub={`avg R ${s.avg_r_multiple == null ? "—" : s.avg_r_multiple.toFixed(2)}`} />
    </div>
  );
}

function RulesResult({ r }: { r: BtRulesResult }) {
  return (
    <div className="space-y-4" data-testid="bt-rules-result">
      <Notes warnings={r.warnings} notes={r.notes} />
      <ReportKpis r={r} testId="bt-kpis" />
      <p className="text-xs text-slate-400">
        {fmtTime(r.period.start)} to {fmtTime(r.period.end)} · signal: {r.signal.description}
        {r.buy_and_hold && <> · gold itself moved {arrow(r.buy_and_hold.change_pct)}{pct(r.buy_and_hold.change_pct)} ({r.buy_and_hold.from.toFixed(2)} → {r.buy_and_hold.to.toFixed(2)})</>}
      </p>
      <div className="grid grid-cols-1 gap-4 lg:grid-cols-[minmax(0,2fr)_minmax(0,1fr)]">
        <Panel title="Balance after each closed trade (USD)">
          {r.equity_curve.length > 1 ? <StepChart rows={r.equity_curve.map((p) => ({ at: p.at, v: p.equity }))} color={C.gold} testId="bt-equity" /> : <p className="text-slate-500">No closed trade.</p>}
        </Panel>
        <Panel title="What the rules did">
          <div className="space-y-3">
            <Counts title="Decisions" d={r.counts} />
            <Counts title="Vetoes" d={r.vetoes} />
            <Counts title="Refused at the fill" d={r.rejections} />
          </div>
        </Panel>
      </div>
      <Panel title="Trades" testId="bt-trades">
        <Trades trades={r.trades} testId="bt-trade-table" />
        {r.open_at_end && <p className="mt-2 text-xs text-slate-500">One position was still open when the stored bars ended; it is not counted.</p>}
      </Panel>
    </div>
  );
}

function ReplayResult({ r }: { r: BtReplayResult }) {
  const o = Object.entries(r.overrides);
  return (
    <div className="space-y-4" data-testid="bt-replay-result">
      <Notes warnings={r.warnings} notes={r.notes} />
      <p className="text-sm text-slate-300">
        {r.decisions.length} stored decision(s) from {fmtTime(r.period.start)} to {fmtTime(r.period.end)}.{" "}
        {o.length ? <>Changed: {o.map(([k, v]) => `${k} = ${String(v)}`).join(", ")}. </> : "No setting changed: the replay should match the original. "}
        <b className={r.changed ? "text-gold-300" : ""}>{r.changed} decision(s) would have been different.</b>
        {r.could_not_replay > 0 && <span className="text-bear"> {r.could_not_replay} could not be replayed (inputs from an older version).</span>}
      </p>
      <div className="grid grid-cols-1 gap-4 xl:grid-cols-2">
        <Panel title="As decided (original settings)"><ReportKpis r={r.original} testId="bt-original" compact /></Panel>
        <Panel title="With the changed settings"><ReportKpis r={r.replayed} testId="bt-replayed" compact /></Panel>
      </div>
      <Panel title="Decisions" testId="bt-decisions">
        <div className="tbl-scroll max-h-[480px] overflow-y-auto">
          <table className="tbl">
            <thead><tr><th>Decided</th><th>Original</th><th>Replayed</th><th>Reason (replayed)</th></tr></thead>
            <tbody>
              {r.decisions.map((d) => (
                <tr key={d.id} className={d.changed ? "[&>td]:bg-gold-500/5" : ""}>
                  <td className="whitespace-nowrap font-mono">{fmtTime(d.at)}</td>
                  <td className={DECISION_CLS[d.original] ?? ""}>{decisionLabel(d.original)}</td>
                  <td className={DECISION_CLS[d.replayed ?? ""] ?? ""}>{d.error ? "—" : <>{decisionLabel(d.replayed)}{d.changed && <span className="chip ml-2 border-gold-500/40 text-gold-400">changed</span>}</>}</td>
                  <td className="text-slate-400">{d.error ?? d.why}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </Panel>
      <Panel title="Trades with the changed settings"><Trades trades={r.replayed.trades} testId="bt-replay-trades" /></Panel>
    </div>
  );
}

function RunDetail({ id }: { id: string }) {
  const r = useApi<BtRun>(`backtests/${id}`, 4000);
  if (!r.data) return <p className="text-slate-500">{r.loading ? "Loading…" : `Unavailable (${r.error})`}</p>;
  const d = r.data;
  if (d.status === "queued" || d.status === "running") return <p className="text-gold-300" role="status">Running… this usually takes under a minute.</p>;
  if (d.status === "failed") return <p className="text-bear" role="alert" data-testid="bt-failed">Failed: {d.error}</p>;
  if (!d.result) return null;
  return d.kind === "rules" ? <RulesResult r={d.result as BtRulesResult} /> : <ReplayResult r={d.result as BtReplayResult} />;
}

function Runs({ runs, selected, onSelect }: { runs: BtRunSummary[]; selected: string | null; onSelect: (id: string) => void }) {
  if (!runs.length) return <p className="text-slate-500">No backtest has been run yet.</p>;
  return (
    <div className="tbl-scroll">
      <table className="tbl" data-testid="bt-runs">
        <thead><tr><th>Started</th><th>Type</th><th>Period</th><th>Status</th><th>Result</th></tr></thead>
        <tbody>
          {runs.map((r) => {
            const h = r.headline;
            return (
              <tr key={r.id} onClick={() => onSelect(r.id)} className={`cursor-pointer ${selected === r.id ? "[&>td]:bg-ink-800" : ""}`}>
                <td className="whitespace-nowrap font-mono">
                  <button type="button" className="text-left hover:text-gold-300" onClick={() => onSelect(r.id)} aria-label={`Show backtest from ${fmtTime(r.created_at)}`}>{fmtTime(r.created_at)}</button>
                </td>
                <td>{r.kind === "rules" ? `rules · ${r.params.signal === "ema_trend" ? "EMA trend" : "H4 structure"}` : "decision replay"}</td>
                <td className="whitespace-nowrap font-mono">{r.params.start} → {r.params.end}</td>
                <td className={STATUS_CLS[r.status]}>{r.status}</td>
                <td className="whitespace-nowrap font-mono">
                  {h?.return_pct != null && <span className={pnlCls(h.return_pct)}>{arrow(h.return_pct)}{pct(h.return_pct)} · {h.trades} trades</span>}
                  {h?.changed != null && <span>{h.changed} of {h.decisions} changed</span>}
                </td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}

export function BacktestView() {
  const ov = useApi<BtOverview>("backtests", 10_000);
  const [selected, setSelected] = useState<string | null>(null);
  const [tab, setTab] = useState<"rules" | "replay">("rules");
  const first = ov.data?.runs[0]?.id ?? null;
  useEffect(() => { if (!selected && first) setSelected(first); }, [first, selected]);

  return (
    <div className="space-y-4">
      <PageHeader title="Backtesting">
        Tests the risk rules and the trade simulator on stored price history, and replays the team&apos;s real decisions under other
        settings. Every result is a historical simulation, labelled as such, and never mixed with the paper account.
      </PageHeader>
      {!ov.data ? (
        <Panel title="Backtesting"><p className="text-slate-500">{ov.loading ? "Loading…" : `Unavailable (${ov.error})`}</p></Panel>
      ) : (
        <>
          <div className="grid grid-cols-1 gap-4 xl:grid-cols-[minmax(0,2fr)_minmax(0,3fr)]">
            <Panel
              title="New backtest"
              testId="bt-new"
              actions={
                <div role="tablist" aria-label="Backtest type" className="flex gap-1">
                  {(["rules", "replay"] as const).map((k) => (
                    <button key={k} role="tab" aria-selected={tab === k} type="button" onClick={() => setTab(k)}
                      className={`rounded-md px-2.5 py-1 text-xs transition-colors ${tab === k ? "bg-gold-500 font-medium text-ink-950" : "text-slate-300 hover:bg-ink-800"}`}>
                      {k === "rules" ? "Rules" : "Decision replay"}
                    </button>
                  ))}
                </div>
              }
            >
              <p className="mb-3 text-xs text-slate-400">
                {tab === "rules"
                  ? "A mechanical signal stands in for the AI team; every signal then goes through the live risk rules and the paper simulator, one H4 close at a time, seeing only the bars that existed then."
                  : "Recomputes each stored team decision from its saved inputs with the settings below, then trades the original and the changed approvals the same way. The analysts' and Claude's judgements are the real ones."}
              </p>
              <RunForm key={tab} kind={tab} ov={ov.data} onStarted={(id) => { setSelected(id); ov.reload(); }} />
            </Panel>
            <div className="space-y-4">
              <Panel title="Stored history" testId="bt-history"><History c={ov.data.coverage} onLoaded={ov.reload} /></Panel>
              <Panel title="Past backtests"><Runs runs={ov.data.runs} selected={selected} onSelect={setSelected} /></Panel>
            </div>
          </div>
          {selected && (
            <section className="space-y-2 border-t border-ink-700 pt-4" aria-label="Backtest result">
              <h2 className="text-base font-semibold text-white">Result</h2>
              <RunDetail key={selected} id={selected} />
            </section>
          )}
        </>
      )}
    </div>
  );
}
