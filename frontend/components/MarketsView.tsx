"use client";
import { Panel } from "@/components/ui";
import { PROVIDER_KEY, PROVIDER_NOTE, fmtSpread, marketProvider, providerName } from "@/lib/providers";
import type { Macro, ProviderStatus, Quote } from "@/lib/types";
import { fmtClock } from "@/lib/time";
import { useApi } from "@/lib/useApi";

function digits(sym: string) { return sym.includes("JPY") || sym.startsWith("XA") ? (sym === "XAGUSD" ? 3 : 2) : 5; }

export function MarketsView() {
  const quotes = useApi<Quote[]>("market/quotes", 15_000);
  const macro = useApi<Macro[]>("market/macro", 300_000);
  const providers = useApi<Record<string, ProviderStatus>>("providers", 60_000);
  const src = marketProvider(providers.data);
  return (
    <div className="space-y-4">
      <div>
        <h1 className="text-lg font-semibold">Live Markets</h1>
        <p className="text-sm text-slate-400">
          Source: {providerName(src)}{src && PROVIDER_NOTE[src] ? ` (${PROVIDER_NOTE[src]})` : ""}. Crypto prices need an adapter that isn&apos;t built yet.
        </p>
      </div>
      <Panel title="Quotes" testId="panel-quotes">
        {quotes.data && quotes.data.length ? (
          <table className="w-full text-sm">
            <thead className="text-left text-xs text-slate-500">
              <tr><th className="py-1">Instrument</th><th className="text-right">Bid</th><th className="text-right">Ask</th><th className="text-right">Spread</th><th className="text-right">Time</th><th className="text-right">Age</th></tr>
            </thead>
            <tbody className="font-mono">
              {quotes.data.map((q) => (
                <tr key={q.instrument} className="border-t border-ink-800">
                  <td className="py-1 font-sans">{q.instrument} <span className="text-xs text-slate-500">{q.display_name}</span></td>
                  <td className="text-right">{q.bid.toFixed(digits(q.instrument))}</td>
                  <td className="text-right">{q.ask.toFixed(digits(q.instrument))}</td>
                  <td className="text-right text-slate-400">{fmtSpread(q, digits(q.instrument))}</td>
                  <td className="text-right text-slate-400">{fmtClock(q.ts)}</td>
                  <td className={`text-right ${q.age_seconds > (q.provider === "twelvedata" ? 420 : 90) ? "text-gold-400" : "text-slate-400"}`}>{q.age_seconds}s</td>
                </tr>
              ))}
            </tbody>
          </table>
        ) : <p className="text-slate-500">{quotes.loading ? "Loading…" : `No quotes stored. Configure ${PROVIDER_KEY[src ?? "twelvedata"]} in .env.`}</p>}
      </Panel>
      <Panel title="Rates, inflation & dollar (FRED)" testId="panel-macro">
        {macro.data && macro.data.length ? (
          <table className="w-full text-sm">
            <thead className="text-left text-xs text-slate-500"><tr><th className="py-1">Series</th><th className="text-right">Value</th><th className="text-right">Change</th><th className="text-right">As of</th></tr></thead>
            <tbody>
              {macro.data.map((m) => (
                <tr key={m.series_id} className="border-t border-ink-800">
                  <td className="py-1">{m.name} <span className="font-mono text-xs text-slate-500">{m.series_id}</span></td>
                  <td className="text-right font-mono">{m.value.toLocaleString(undefined, { maximumFractionDigits: 3 })}</td>
                  <td className={`text-right font-mono ${m.change === null ? "" : m.change >= 0 ? "text-bull" : "text-bear"}`}>{m.change === null ? "—" : m.change.toFixed(3)}</td>
                  <td className="text-right font-mono text-slate-400">{m.date}</td>
                </tr>
              ))}
            </tbody>
          </table>
        ) : <p className="text-slate-500">{macro.loading ? "Loading…" : "No macro data stored. Configure FRED_API_KEY in .env."}</p>}
      </Panel>
    </div>
  );
}
