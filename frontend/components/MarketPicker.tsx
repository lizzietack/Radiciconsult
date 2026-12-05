"use client";
import { usePathname, useRouter } from "next/navigation";
import type { MarketsOverview } from "@/lib/types";
import { useApi } from "@/lib/useApi";

/** Chooses which switched-on market a page shows (kept in ?symbol=, so links and reloads keep it). */
export function MarketPicker({ symbol }: { symbol: string }) {
  const m = useApi<MarketsOverview>("markets", 120_000);
  const router = useRouter();
  const path = usePathname();
  const on = (m.data?.markets ?? []).filter((x) => x.enabled).map((x) => x.symbol);
  const options = on.includes(symbol) ? on : [symbol, ...on];
  if (options.length <= 1) return null;
  return (
    <label className="flex items-center gap-2 text-sm text-slate-400">
      Market
      <select data-testid="market-picker" value={symbol}
        onChange={(e) => router.replace(e.target.value === "XAUUSD" ? path : `${path}?symbol=${e.target.value}`)}
        className="rounded-md border border-ink-600 bg-ink-800 px-2 py-1 font-mono text-slate-100">
        {options.map((s) => <option key={s} value={s}>{s}</option>)}
      </select>
    </label>
  );
}
