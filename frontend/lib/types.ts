export type Quote = {
  instrument: string; asset_class: string; display_name: string; bid: number; ask: number; mid: number;
  spread: number | null; quote_type: "bid_ask" | "last"; ts: string; provider: string; tradeable: boolean;
  age_seconds: number; retrieved_at: string;
};
export type CandleSeries = {
  instrument: string; timeframe: string; provider: string; volume_type: string;
  freshness: { status: string; latest: string | null; age_seconds?: number };
  validation: { status: string; issues: { severity: string; code: string; [k: string]: unknown }[] };
  candles: { ts: string; open: number; high: number; low: number; close: number; volume: number | null; complete: boolean }[];
};
export type Macro = {
  series_id: string; name: string; unit: string; frequency: string; value: number; date: string;
  previous: number | null; change: number | null; provider: string; retrieved_at: string;
};
export type News = {
  id: string; provider: string; source: string; url: string; title: string; summary: string;
  published_at: string; retrieved_at: string; topics: string[]; relevance: number;
};
export type EconEvent = {
  id: string; provider: string; country: string; event: string; scheduled_at: string; time_known: boolean;
  importance: string; actual: number | null; forecast: number | null; previous: number | null; unit: string | null;
  source_url: string | null;
};
export type ProviderStatus = {
  provider: string; state: string; configured: boolean; updated_at?: string; role?: string;
  credits?: { minute_used: number; minute_limit: number; day_used: number; day_limit: number };
  jobs: Record<string, { state: string; at: string; detail: string | null; records: number | null; last_success?: string | null }>;
};
export type JudgeVerdict = {
  id: string; instrument: string; created_at: string; status: "ok" | "skipped" | "error";
  direction: "BULLISH" | "BEARISH" | "NEUTRAL" | "NO_TRADE"; confidence: number | null;
  verdict: { summary?: string; horizon?: string; key_drivers?: string[]; risks?: string[]; invalidation?: string; data_concerns?: string[] };
  requested_model: string; served_model: string | null; effort: string; error: string | null;
  snapshot: { id: string; validation_status: string | null; as_of: string | null };
};
export type JudgeLatest = {
  judge: { configured: boolean; enabled: boolean; model: string; effort: string; interval_minutes: number;
    calls_today: number | null; max_calls_per_day: number };
  verdict: JudgeVerdict | null;
};
