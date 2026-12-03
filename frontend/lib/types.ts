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

export type Cite = { evidence_id: string; statement: string; source: string; observed_at: string; is_estimate: boolean; why: string };
export type AnalystReport = {
  id: string; role: string; status: "ok" | "withdrawn"; bias: string; confidence: number | null;
  timeframe: string | null; horizon: string | null; summary: string;
  supporting_evidence: Cite[]; opposing_evidence: Cite[]; evidence_ids: string[];
  key_levels: { price: number; kind: string; note: string }[];
  expected_conditions: string; invalidation: string; hypotheses: string[]; data_sources: string[];
  extra: Record<string, any>; model_id: string | null; served_model: string | null; attempts: number;
  error: string | null; created_at: string;
};
export type TeamRole = { role: string; title: string; model_id: string; model: string | null; local: boolean | null; usable: boolean; problem: string | null };
export type TeamConfig = { enabled: boolean; interval_minutes: number; max_minutes: number; cloud_llm_enabled: boolean; fallbacks: string[]; roles: TeamRole[] };
export type AnalysisRun = {
  id: string; instrument: string; started_at: string; finished_at: string | null; status: string; trigger: string;
  risk: Record<string, any>; tally: Record<string, any>; error: string | null; reports: AnalystReport[];
  usage: { calls: number; tokens_in: number; tokens_out: number; seconds: number; est_cost_usd: number; failures: number };
  judge_verdict: JudgeVerdict | null; evidence_count: number;
};
export type AnalysisLatest = { team: TeamConfig; run: AnalysisRun | null };
export type ModelInfo = {
  id: string; provider: string; model: string; local: boolean; approved: boolean; enabled: boolean;
  ctx_window: number | null; est_ram_gb: number | null; cost_in_per_mtok: number; cost_out_per_mtok: number;
  key_configured: boolean | null; usable: boolean; problem: string | null; installed?: boolean | null;
};
export type Usage = { hours: number; total_cost_usd: number; total_calls: number;
  items: { model_id: string; role: string; outcome: string; calls: number; tokens_in: number; tokens_out: number; avg_latency_ms: number | null; est_cost_usd: number }[] };
