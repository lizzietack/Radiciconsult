"use client";
import { ColorType, LineSeries, LineType, createChart, type UTCTimestamp } from "lightweight-charts";
import { useEffect, useRef } from "react";
import { EXIT_LABEL, pnlCls, usd } from "@/lib/paper";
import { Panel, Row } from "@/components/ui";
import { fmtTime } from "@/lib/time";
import type { PaperPerformance } from "@/lib/types";
import { useApi } from "@/lib/useApi";

/** One value per second, ascending (the chart library needs unique, increasing times); the last value wins. */
function points(rows: { at: string; v: number }[]) {
  const m = new Map<number, number>();
  for (const r of rows) m.set(Math.floor(new Date(r.at).getTime() / 1000), r.v);
  return [...m.entries()].sort((a, b) => a[0] - b[0]).map(([t, v]) => ({ time: t as UTCTimestamp, value: v }));
}

/** A single-series step line: the balance changes only when a trade closes. Hover shows the value. */
function StepChart({ rows, color, testId, suffix = "" }: { rows: { at: string; v: number }[]; color: string; testId: string; suffix?: string }) {
  const el = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!el.current) return;
    const c = createChart(el.current, {
      autoSize: true,
      layout: { background: { type: ColorType.Solid, color: "#0b0f15" }, textColor: "#94a3b8" },
      grid: { vertLines: { visible: false }, horzLines: { color: "#161c26" } },
      timeScale: { timeVisible: true, secondsVisible: false, borderColor: "#222a37" },
      rightPriceScale: { borderColor: "#222a37" },
      localization: { priceFormatter: (p: number) => `${p.toFixed(2)}${suffix}` },
    });
    const s = c.addSeries(LineSeries, { color, lineWidth: 2, lineType: LineType.WithSteps, priceLineVisible: false });
    s.setData(points(rows));
    c.timeScale().fitContent();
    return () => c.remove();
  }, [rows, color, suffix]);
  return <div ref={el} data-testid={testId} className="h-[260px] w-full" />;
}

function Tile({ label, value, cls = "", note }: { label: string; value: string; cls?: string; note?: string }) {
  return (
    <div className="rounded border border-ink-700 bg-ink-850 p-3">
      <div className="text-xs text-slate-500">{label}</div>
      <div className={`mt-1 font-mono text-lg ${cls}`}>{value}</div>
      {note && <div className="text-[11px] text-slate-500">{note}</div>}
    </div>
  );
}

export function PerformanceView() {
  const perf = useApi<PaperPerformance>("paper/performance", 60_000);
  if (!perf.data) return <Panel title="Performance"><p className="text-slate-500">{perf.loading ? "Loading…" : `Unavailable (${perf.error})`}</p></Panel>;
  const { summary: s, equity_curve, drawdown: dd, since } = perf.data;
  const none = s.trades === 0;

  return (
    <div className="space-y-4">
      <p className="text-sm text-slate-400">
        Results of the simulated paper account since {fmtTime(since)}, after spread, slippage, commission and financing.
        Prediction accuracy and per-analyst performance come in Phase 7.
      </p>

      <div className="grid grid-cols-2 gap-3 md:grid-cols-4" data-testid="perf-metrics">
        <Tile label="closed trades" value={String(s.trades)} note={none ? undefined : `${s.wins} won · ${s.losses} lost`} />
        <Tile label="win rate" value={s.win_rate_pct == null ? "—" : `${s.win_rate_pct}%`} />
        <Tile label="profit factor" value={s.profit_factor == null ? "—" : s.profit_factor.toFixed(2)} note={!none && s.losses === 0 ? "no losing trade yet" : undefined} />
        <Tile label="net P&L" value={usd(s.net_pnl, true)} cls={pnlCls(s.net_pnl)} />
        <Tile label="max drawdown" value={`${dd.max_pct.toFixed(2)}%`} note={usd(dd.max_usd)} />
        <Tile label="current drawdown" value={`${dd.current_pct.toFixed(2)}%`} />
        <Tile label="average R per trade" value={s.avg_r_multiple == null ? "—" : s.avg_r_multiple.toFixed(2)} note="realised, after costs" />
        <Tile label="average planned R:R" value={s.avg_planned_rr == null ? "—" : s.avg_planned_rr.toFixed(2)} note="from the trade plans" />
      </div>

      {none ? (
        <Panel title="Equity curve" testId="perf-empty">
          <p className="text-slate-500">
            No closed paper trades yet, so there is no curve to draw. The account trades only decisions the team approved (BUY or SELL with no veto).
          </p>
        </Panel>
      ) : (
        <div className="grid gap-4 lg:grid-cols-2">
          <Panel title="Equity (USD, closed trades)" testId="perf-equity">
            <StepChart rows={equity_curve.map((p) => ({ at: p.at, v: p.equity }))} color="#d4a937" testId="equity-chart" />
          </Panel>
          <Panel title="Drawdown from peak (%)" testId="perf-drawdown">
            <StepChart rows={dd.series.map((p) => ({ at: p.at, v: -p.drawdown_pct }))} color="#ef4444" testId="drawdown-chart" suffix="%" />
          </Panel>
        </div>
      )}

      <div className="grid gap-4 md:grid-cols-2">
        <Panel title="Costs paid" testId="perf-costs">
          <Row k="gross P&L (mid to mid)" v={usd(s.gross_pnl, true)} />
          <Row k="spread and slippage" v={usd(s.costs.execution)} />
          <Row k="commission" v={usd(s.costs.commission)} />
          <Row k="swap (financing)" v={usd(s.costs.swap)} />
          <Row k="net P&L" v={<span className={pnlCls(s.net_pnl)}>{usd(s.net_pnl, true)}</span>} />
        </Panel>
        <Panel title="Trades" testId="perf-trades">
          <Row k="average win" v={usd(s.avg_win)} />
          <Row k="average loss" v={usd(s.avg_loss)} />
          {Object.entries(s.exit_reasons).map(([k, n]) => <Row key={k} k={`closed by ${EXIT_LABEL[k] ?? k}`} v={n} />)}
          {none && <p className="text-slate-500">No closed trades yet.</p>}
        </Panel>
      </div>
      <p className="text-xs text-slate-500">Simulated results only. Not financial advice.</p>
    </div>
  );
}
