"use client";
import { useState } from "react";
import type { EconEvent } from "@/lib/types";
import { fmtTime } from "@/lib/time";
import { useApi } from "@/lib/useApi";

const IMP: Record<string, string> = { high: "text-bear", medium: "text-gold-400", low: "text-slate-400", unknown: "text-slate-500" };

export function CalendarView() {
  const [imp, setImp] = useState<"low" | "medium" | "high">("medium");
  const ev = useApi<EconEvent[]>(`calendar?days_back=1&days_ahead=21&min_importance=${imp}`, 300_000);
  return (
    <div className="space-y-4">
      <div>
        <h1 className="text-lg font-semibold">Economic Calendar</h1>
        <p className="text-sm text-slate-400">
          Finnhub calendar (exact times and forecasts, if your plan includes it) plus FRED&apos;s scheduled US release dates.
          FRED gives dates only, shown as &quot;time TBC&quot;.
        </p>
      </div>
      <div className="flex gap-1">
        {(["low", "medium", "high"] as const).map((l) => (
          <button key={l} onClick={() => setImp(l)} aria-pressed={imp === l}
            className={`rounded px-2 py-0.5 text-xs ${imp === l ? "bg-gold-500 text-ink-950" : "bg-ink-800 text-slate-300"}`}>{l}+</button>
        ))}
      </div>
      {ev.data && ev.data.length ? (
        <table data-testid="calendar-table" className="w-full text-sm">
          <thead className="text-left text-xs text-slate-500"><tr><th className="py-1">Time</th><th>Ctry</th><th>Event</th><th>Impact</th><th className="text-right">Actual</th><th className="text-right">Forecast</th><th className="text-right">Previous</th><th>Source</th></tr></thead>
          <tbody>
            {ev.data.map((e) => (
              <tr key={e.id} className="border-t border-ink-800">
                <td className="py-1 font-mono text-xs">{e.time_known ? fmtTime(e.scheduled_at) : `${e.scheduled_at.slice(0, 10)} · time TBC`}</td>
                <td>{e.country}</td><td>{e.event}</td>
                <td className={IMP[e.importance] ?? ""}>{e.importance}</td>
                {[e.actual, e.forecast, e.previous].map((v, i) => <td key={i} className="text-right font-mono">{v === null ? "—" : `${v}${e.unit ?? ""}`}</td>)}
                <td className="text-xs text-slate-500">{e.source_url ? <a className="hover:text-gold-400" href={e.source_url} target="_blank" rel="noopener noreferrer">{e.provider}</a> : e.provider}</td>
              </tr>
            ))}
          </tbody>
        </table>
      ) : <p className="text-slate-500">{ev.loading ? "Loading…" : "No events stored. Configure FRED_API_KEY and/or FINNHUB_API_KEY in .env."}</p>}
    </div>
  );
}
