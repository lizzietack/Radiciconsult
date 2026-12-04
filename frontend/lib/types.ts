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

export type DebateMessage = {
  seq: number; round: number; speaker_role: string; target_role: string;
  stance: "challenge" | "rebuttal" | "concession" | "support"; claim: string; evidence_ids: string[];
  served_model: string | null; created_at: string;
};
export type DebateLog = {
  held?: boolean; reason?: string; rounds?: number; stopped_because?: string | null; tokens?: number;
  turns?: { role: string; round: number; ok: boolean; tokens: number; error: string | null }[];
  reassessment?: { role: string; ok: boolean; decision?: string; bias?: string; error?: string }[];
};
export type Vote = {
  role: string; report_id: string | null; stage: string; original_direction: string; direction: string;
  confidence: number | null; components: Record<string, any>; weight: number;
};
export type TradePlan = {
  side: "long" | "short"; entry: number; stop: number; target: number | null; reward_risk: number | null;
  stop_distance: number | null; position_oz: number | null; risk_usd: number | null; notional_usd: number | null;
  invalidation: string | null; horizon: string | null;
};
export type Consensus = {
  id: string; run_id: string; instrument: string; created_at: string;
  decision: string; pre_veto_decision: string; vote_decision: string | null;
  judge_direction: string | null; judge_confidence: number | null;
  bullish_pct: number; bearish_pct: number; neutral_pct: number; voters: number; withdrawn: number;
  weighted_score: number | null; weighted_confidence: number | null; disagreement: number | null;
  risk_status: "approved" | "vetoed" | "not_applicable"; approved: boolean;
  veto_reasons: string[]; no_trade_reasons: string[]; trade_plan: TradePlan | null; reasoning: string[];
  config: Record<string, any> | null; context: Record<string, any> | null; votes: Vote[];
};
export type RunWithDebate = AnalysisRun & {
  revised: AnalystReport[]; debate: DebateLog; debate_messages: DebateMessage[]; consensus: Consensus | null;
};
export type ConsensusLatest = { consensus: Consensus | null; run: RunWithDebate | null };
export type ConsensusHistoryItem = {
  id: string; run_id: string; created_at: string; decision: string; pre_veto_decision: string;
  judge_direction: string | null; weighted_score: number | null; disagreement: number | null;
  risk_status: string; changed: boolean;
};
export type Verification = { consensus_id: string; reproducible: boolean; differences: string[] };

// ---------- Phase 5: monitoring and data quality ----------
export type Position = { bias: string; confidence: number | null; status: string };
export type MonitorRun = {
  id: string; started_at: string; finished_at: string | null; minutes: number | null; status: string; trigger: string;
  error: string | null; counts: Record<string, number> | null;
  decision: string | null; pre_veto_decision: string | null; judge_direction: string | null; judge_confidence: number | null;
  weighted_score: number | null; risk_status: string | null;
  debate: { held: boolean; rounds: number; messages: number; failed_turns: number; not_reassessed: number };
  withdrawn: string[]; fallbacks: string[]; usage: { calls: number; failed_calls: number; cost_usd: number };
  positions: Record<string, { original: Position | null; final: Position | null; decision: string | null }>;
};
export type Monitor = {
  roles: string[]; runs: MonitorRun[];
  schedule: { interval_minutes: number; last_scheduled_at: string | null; next_estimate: string | null; market_open: boolean };
  today: { since: string; calls: number; cost_usd: number; runs: number };
};
export type SnapshotInput = {
  freshness: { status: string; latest: string | null; age_seconds?: number };
  validation: string; issues: { code: string; detail?: string }[]; bars: number;
};
export type Snapshot = {
  id: string; instrument: string; created_at: string; validation_status: string;
  data_quality: { market_open: boolean; inputs: Record<string, SnapshotInput>; blocking: string[]; warnings: string[] };
};
