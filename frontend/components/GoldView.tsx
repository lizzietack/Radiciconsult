"use client";
import { useState } from "react";
import { CandleChart } from "@/components/CandleChart";
import { DataQuality } from "@/components/DataQuality";
import { JudgeCard } from "@/components/JudgeCard";
import { DecisionSummary } from "@/components/Decision";
import { PageHeader, Panel, Row, Status } from "@/components/ui";
import { PROVIDER_KEY, PROVIDER_NOTE, fmtSpread, marketProvider, providerName } from "@/lib/providers";
import type { CandleSeries, ConsensusHistoryItem, ConsensusLatest, JudgeLatest, EconEvent, Macro, ProviderStatus, Quote, Snapshot } from "@/lib/types";
import { fmtTime } from "@/lib/time";
import { useApi } from "@/lib/useApi";

const TFS = ["M5", "M15", "M30", "H1", "H4", "D1", "W1"] as const;
const MACRO_KEYS = ["DTWEXBGS", "DGS10", "DFII10", "T10YIE", "DFF"];

type Summary = { quote: Quote | null; daily: { prev_close: number; change: number; change_pct: number; day_high: number; day_low: number } | null };

export function GoldView() {
  const [tf, setTf] = useState<(typeof TFS)[number]>("H1");
  const candles = useApi<CandleSeries>(`market/candles/XAUUSD?timeframe=${tf}&limit=500`, 30_000);
  const summary = useApi<Summary>("market/summary/XAUUSD", 15_000);
  const macro = useApi<Macro[]>("market/macro", 300_000);
  const events = useApi<EconEvent[]>("calendar?days_back=0&days_ahead=7&min_importance=high", 300_000);
  const providers = useApi<Record<string, ProviderStatus>>("providers", 60_000);
  const latest = useApi<ConsensusLatest>("consensus/XAUUSD/latest", 60_000);
  const history = useApi<ConsensusHistoryItem[]>("consensus/XAUUSD/history?limit=200", 120_000);
  const judge = useApi<JudgeLatest>("judge/XAUUSD/latest", 60_000);
  const snap = useApi<Snapshot>("market/snapshots/XAUUSD/latest", 120_000);
  const c = latest.data?.consensus ?? null;
  const q = summary.data?.quote;
  const src = candles.data?.provider ?? q?.provider ?? marketProvider(providers.data);
  const d = summary.data?.daily;

  return (
    <div className="space-y-4">
      <PageHeader
        title="Gold Intelligence · XAUUSD"
        actions={
          <div data-testid="price-header" className="text-right font-mono tabular">
            {q ? (
              <>
                <div className="text-2xl font-medium text-white">{q.mid.toFixed(2)}</div>
                <div className="text-xs text-slate-400">
                  {q.quote_type === "last" ? <>last price · spread {fmtSpread(q, 2)}</> : <>bid {q.bid.toFixed(2)} · ask {q.ask.toFixed(2)} · spread {fmtSpread(q, 2)}</>}
                </div>
                {d && <div className={`text-xs ${d.change >= 0 ? "text-bull" : "text-bear"}`}>{d.change >= 0 ? "▲ +" : "▼ "}{d.change.toFixed(2)} ({d.change_pct.toFixed(2)}%) today</div>}
                <div className="text-xs text-slate-500">as of {fmtTime(q.ts)}</div>
              </>
            ) : (
              <span className="text-sm text-slate-500">{summary.loading ? "loading…" : `No price yet: configure ${PROVIDER_KEY[src ?? "twelvedata"] ?? "the market data key"} in .env`}</span>
            )}
          </div>
        }
      >
        <p data-testid="price-source">
          Source: {providerName(src)}{src && PROVIDER_NOTE[src] ? ` (${PROVIDER_NOTE[src]})` : ""}. Times in UTC = Africa/Accra.
        </p>
      </PageHeader>

      <div role="tablist" aria-label="Timeframe" className="flex flex-wrap gap-1">
        {TFS.map((t) => (
          <button key={t} role="tab" aria-selected={tf === t} onClick={() => setTf(t)}
            className={`min-h-8 rounded-md px-3 font-mono text-xs transition-colors ${tf === t ? "bg-gold-500 font-medium text-ink-950" : "bg-ink-800 text-slate-300 hover:bg-ink-700 hover:text-white"}`}>
            {t}
          </button>
        ))}
      </div>

      <div className="grid grid-cols-1 gap-4 xl:grid-cols-[minmax(0,1fr)_320px]">
        <Panel title={`XAUUSD ${tf}`} testId="panel-chart">
          {candles.data && candles.data.candles.length > 0 ? (
            <>
              <CandleChart series={candles.data} plan={c?.trade_plan} approved={c?.approved ?? false} decisions={history.data ?? []} />
              <p data-testid="chart-legend" className="mt-1 text-xs text-slate-500">
                Markers: one per team decision. ▲ BUY / ▼ SELL in green or red; gold = proposed but blocked by the rules; grey dot = no trade or wait.
                {c?.trade_plan ? ` Lines: the latest proposed ${c.trade_plan.side} entry, stop and target${c.approved ? "" : " (dashed: not approved)"}.` : ""}
              </p>
              <div className="mt-2 flex flex-wrap gap-4 text-xs text-slate-400">
                <span>freshness: <b data-testid="freshness">{candles.data.freshness.status}</b></span>
                <span>validation: <b>{candles.data.validation.status}</b></span>
                {candles.data.validation.issues.slice(0, 3).map((i, n) => <span key={n} className="text-gold-400">{i.code}</span>)}
                <span>bars: {candles.data.candles.length}</span>
              </div>
            </>
          ) : (
            <p data-testid="no-candles" className="text-slate-500">
              {candles.loading ? "Loading…" : candles.error ? `Unavailable (${candles.error})` : "No validated candles stored for this timeframe yet."}
            </p>
          )}
        </Panel>
        <div className="space-y-4">
          <Panel title="Team decision" testId="panel-decision">
            {latest.data ? <DecisionSummary c={c} /> : <p className="text-slate-500">{latest.loading ? "Loading…" : `Unavailable (${latest.error})`}</p>}
          </Panel>
          <Panel title="Claude's judgement" testId="panel-judge">
            {judge.data ? <JudgeCard data={judge.data} full /> : <p className="text-slate-500">{judge.loading ? "Loading…" : `Unavailable (${judge.error})`}</p>}
          </Panel>
          <Panel title="Data quality (latest snapshot)" testId="panel-data-quality">
            {snap.data || snap.error === "HTTP 404" ? <DataQuality snap={snap.data} /> : <p className="text-slate-500">{snap.loading ? "Loading…" : `Unavailable (${snap.error})`}</p>}
          </Panel>
          <Panel title="Intermarket (FRED, daily)">
            {macro.data && macro.data.length ? (
              macro.data.filter((m) => MACRO_KEYS.includes(m.series_id)).map((m) => (
                <Row key={m.series_id} k={m.name} v={<span title={`as of ${m.date}`}>{m.value.toFixed(2)}{m.unit === "%" ? "%" : ""}{m.change !== null && <span className={m.change >= 0 ? " text-bull" : " text-bear"}> {m.change >= 0 ? "▲" : "▼"}</span>}</span>} />
              ))
            ) : <p className="text-slate-500">No macro data: configure FRED_API_KEY.</p>}
          </Panel>
          <Panel title="High-impact events (7d)">
            {events.data && events.data.length ? (
              <ul className="space-y-1.5">
                {events.data.slice(0, 8).map((e) => (
                  <li key={e.id} className="text-xs">
                    <span className="font-mono text-slate-400">{e.time_known ? fmtTime(e.scheduled_at) : `${e.scheduled_at.slice(0, 10)} (time TBC)`}</span>
                    <div>{e.country} · {e.event}</div>
                  </li>
                ))}
              </ul>
            ) : <p className="text-slate-500">No upcoming high-impact events stored.</p>}
          </Panel>
          <Panel title="Feed">
            <Row k="quote age" v={q ? `${q.age_seconds}s` : "—"} />
            <Row k="tradeable" v={q ? <Status ok={q.tradeable} label={q.tradeable ? "yes" : "no (market closed?)"} /> : "—"} />
          </Panel>
        </div>
      </div>
    </div>
  );
}
