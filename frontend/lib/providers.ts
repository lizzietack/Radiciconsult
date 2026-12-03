import type { ProviderStatus, Quote } from "@/lib/types";

export const PROVIDER_NAME: Record<string, string> = {
  twelvedata: "Twelve Data", oanda: "OANDA", fred: "FRED", finnhub: "Finnhub",
};
export const PROVIDER_KEY: Record<string, string> = {
  twelvedata: "TWELVEDATA_API_KEY", oanda: "OANDA_API_TOKEN", fred: "FRED_API_KEY", finnhub: "FINNHUB_API_KEY",
};
// What the prices are, so the UI never over-claims.
export const PROVIDER_NOTE: Record<string, string> = {
  twelvedata: "aggregated OTC prices, last price only (no bid/ask), no volume; polled every 5 min",
  oanda: "indicative OTC bid/ask prices, tick volume; polled every 15 s",
};

export function providerName(p: string | undefined | null): string {
  return p ? PROVIDER_NAME[p] ?? p : "—";
}

/** The configured market-data provider, from /providers. */
export function marketProvider(providers: Record<string, ProviderStatus> | null | undefined): string | null {
  if (!providers) return null;
  return Object.values(providers).find((p) => p.role === "market_data")?.provider ?? null;
}

/** "n/a" for last-price quotes: their spread is unknown, not zero. */
export function fmtSpread(q: Quote, digits: number): string {
  return q.spread === null ? "n/a" : q.spread.toFixed(digits);
}
