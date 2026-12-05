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
  data_quality: { market_open: boolean; inputs: Record<string, SnapshotInput>; blocking: string[]; warnings: string[]; notes?: string[] };
};

// ---------- Phase 6: paper trading ----------
export type PaperMark = { price: number; at: string; source: string };
export type PaperPosition = {
  id: string; consensus_id: string | null; instrument: string; side: "long" | "short"; qty: number;
  entry_price: number; entry_mid: number; stop: number; target: number | null; planned_rr: number | null;
  rr_at_fill: number | null; risk_usd: number; opened_at: string; max_hold_until: string; status: "open" | "closed";
  closed_at: string | null; exit_price: number | null; exit_reason: string | null; gross_pnl: number | null;
  execution_cost: number | null; commission: number | null; swap: number | null; net_pnl: number | null;
  r_multiple: number | null; floating_pnl?: number; mark?: PaperMark; unit?: string;
};
export type PaperOrder = {
  id: string; instrument: string; consensus_id: string | null; position_id: string | null; purpose: "open" | "close"; side: "buy" | "sell";
  status: "pending" | "filled" | "cancelled" | "rejected"; reason: string | null; requested_at: string;
  decision: string | null; plan: Record<string, unknown>; qty: number | null; filled_at: string | null;
  fill_price: number | null; fill_mid: number | null; spread_cost: number | null; slippage: number | null;
  price_source: string | null;
};
export type PaperAccount = {
  account: {
    id: string; created_at: string; currency: string; starting_balance: number; balance: number;
    floating_pnl: number; equity: number; return_pct: number;
  };
  enabled: boolean; open_position: PaperPosition | null; pending_orders: PaperOrder[]; mark: PaperMark | null;
  assumptions: Record<string, string | number>;
  instrument?: string; unit?: string; price_decimals?: number; other_open_positions?: PaperPosition[];
};
export type PaperSummary = {
  trades: number; wins: number; losses: number; win_rate_pct: number | null; profit_factor: number | null;
  net_pnl: number; gross_pnl: number; avg_win: number | null; avg_loss: number | null; avg_planned_rr: number | null;
  avg_r_multiple: number | null; costs: { execution: number; commission: number; swap: number };
  exit_reasons: Record<string, number>;
};
export type PaperPerformance = {
  summary: PaperSummary; since: string; has_decisions: boolean;
  equity_curve: { at: string; equity: number }[];
  drawdown: { max_usd: number; max_pct: number; current_pct: number; series: { at: string; drawdown_pct: number }[] };
};

// ---------- Phase 7: prediction accountability ----------
export type AccStats = {
  scored: number; unscorable: number; hits: number; hit_rate_pct: number | null;
  by_horizon: Record<string, { n: number; hit_rate_pct: number }>;
  by_direction: Record<string, { n: number; hit_rate_pct: number }>;
  brier?: number | null; calibration?: { range: string; n: number; hit_rate_pct: number | null }[];
};
export type Outcome = {
  id: string; kind: "judge" | "team" | "analyst"; source_id: string; run_id: string | null; role: string | null;
  stage: string | null; direction: string; confidence: number | null; horizon: string; horizon_label: string | null;
  made_at: string; check_at: string; status: "scored" | "unscorable"; reason: string | null;
  ref_price: number | null; outcome_price: number | null; move: number | null; band: number | null;
  realized: string | null; correct: boolean | null; approved: boolean | null; plan_side: string | null;
  stop: number | null; target: number | null; path_hit: string | null; scored_at: string;
};
export type Accuracy = {
  instrument: string; min_outcomes_for_weights: number;
  claude: AccStats;
  team: AccStats & {
    approved: AccStats & { path: Record<string, number> };
    vetoed_or_blocked: AccStats & { path: Record<string, number> };
  };
  analysts: Record<string, AccStats & { weights_use_record: boolean }>;
  pending: { count: number; next: { kind: string; role: string | null; direction: string; horizon: string; made_at: string; check_at: string }[] };
  recent: Outcome[];
};

export type AlertSeverity = "info" | "warning" | "critical";
export type AlertItem = {
  id: string;
  created_at: string;
  occurred_at: string;
  rule: string;
  rule_label: string;
  severity: AlertSeverity;
  instrument: string | null;
  title: string;
  body: string;
  link: string | null;
  payload: Record<string, unknown>;
  unread: boolean;
  deliveries?: Record<string, "pending" | "sent" | "failed" | "gave_up">;
};
export type AlertFeed = { items: AlertItem[]; unread: number; read_through: string | null; enabled: boolean };
export type AlertParam = { kind: "number" | "int" | "bool" | "choice" | "list"; label: string; min: number | null; max: number | null; choices: string[] };
export type AlertRule = {
  key: string;
  label: string;
  description: string;
  severity: AlertSeverity;
  settings: Record<string, unknown> & { enabled: boolean };
  defaults: Record<string, unknown>;
  params: Record<string, AlertParam>;
};
export type TelegramSettings = { enabled: boolean; chat_id: string; chat_name: string; min_severity: AlertSeverity; rules: string[] };
export type TelegramOverview = {
  token_set: boolean;
  settings: TelegramSettings;
  active: boolean;
  last_24h: { sent: number; pending: number; failed: number; gave_up: number };
  last_sent_at: string | null;
  last_error: { error: string; at: string | null } | null;
  last_test: { at: string; ok: boolean; error?: string; bot?: string; chat_id: string } | null;
  severities: AlertSeverity[];
  rules: { key: string; label: string }[];
};
export type TelegramChats = { bot: string | null; chats: { chat_id: string; type: string; name: string }[]; error?: string };
export type AlertRules = { rules: AlertRule[]; channels: { name: string; label: string; status: string }[]; enabled: boolean };

export type SettingItem = {
  key: string; group: string; label: string; help: string; kind: "number" | "int" | "bool" | "choice";
  min: number | null; max: number | null; unit: string; choices: string[];
  value: number | boolean | string; default: number | boolean | string; changed: boolean;
};
export type SettingChange = { id: string; changed_at: string; key: string; label: string; old: unknown; new: unknown; action: "set" | "reset"; source: string };
export type SettingsData = {
  groups: { key: string; label: string; items: SettingItem[] }[];
  fixed: {
    safety: { trading_mode: string; broker_execution: string };
    data: { market_data_provider: string; data_sync_enabled: boolean; twelvedata_symbols: string[]; keys_set: Record<string, boolean> };
    models: Record<string, unknown>;
    schedules: Record<string, unknown>;
    paper_account: { starting_balance: number; min_qty_oz: number };
  };
  history: SettingChange[];
};

// ---------- Phase 7: backtesting ----------
export type BtSetting = { key: string; label: string; help: string; kind: "number" | "int" | "bool" | "choice"; min: number | null; max: number | null; unit: string; choices: string[]; value: unknown };
export type BtRange = { bars: number; first: string | null; last: string | null };
export type BtCoverage = {
  provider: string; H1: BtRange; H4: BtRange;
  events: { count: number; first: string | null; last: string | null };
  decisions: { count: number; first: string | null; last: string | null };
  rules_earliest_start: string | null; history_loaded_at: string | null; history_bars_per_request: number;
  history_last: { ok: boolean; error?: string; detail?: string; results?: Record<string, { received: number; stored: number; rejected: number }>; finished_at: string } | null;
};
export type BtOptions = {
  signals: { key: string; description: string }[]; rules_settings: BtSetting[]; replay_settings: BtSetting[];
  costs: Record<string, number>; starting_balance: number; current: Record<string, unknown>;
};
export type BtRunSummary = {
  id: string; created_at: string; kind: "rules" | "replay"; status: "queued" | "running" | "done" | "failed";
  params: { start: string; end: string; signal?: string; starting_balance: number; settings: Record<string, unknown>; changed: string[]; costs: Record<string, number> };
  error: string | null; started_at: string | null; finished_at: string | null;
  headline?: { trades?: number; return_pct?: number; max_drawdown_pct?: number; changed?: number; decisions?: number; original_return_pct?: number; replayed_return_pct?: number };
};
export type BtTrade = {
  side: "long" | "short"; decided_at: string; opened_at: string; closed_at: string; qty: number; entry_price: number; exit_price: number;
  stop: number; target: number | null; planned_rr: number | null; rr_at_fill: number | null; risk_usd: number; exit_reason: string;
  gross_pnl: number; execution_cost: number; commission: number; swap: number; net_pnl: number; r_multiple: number | null; balance_after: number; decision_id?: string;
};
export type BtReport = {
  summary: PaperSummary & { final_balance: number }; return_pct: number;
  equity_curve: { at: string; equity: number }[];
  drawdown: { max_usd: number; max_pct: number; current_pct: number; series: { at: string; drawdown_pct: number }[] };
  counts: Record<string, number>; vetoes: Record<string, number>; rejections: Record<string, number>;
  trades: BtTrade[]; open_at_end: BtTrade | null; buy_and_hold: { from: number; to: number; change_pct: number } | null;
};
export type BtRulesResult = BtReport & { period: { start: string; end: string }; signal: { key: string; description: string }; warnings: string[]; notes: string[] };
export type BtReplayResult = {
  decisions: { id: string; at: string; original: string; replayed?: string; changed?: boolean; why?: string; error?: string }[];
  changed: number; could_not_replay: number; original: BtReport; replayed: BtReport;
  period: { start: string; end: string }; overrides: Record<string, unknown>; warnings: string[]; notes: string[];
};
export type BtRun = BtRunSummary & { result: BtRulesResult | BtReplayResult | null };
export type BtOverview = { runs: BtRunSummary[]; coverage: BtCoverage; options: BtOptions };

// ---------- Markets (forex via MT5, crypto via Binance) ----------
export type MarketRow = {
  symbol: string; display_name: string; asset_class: string; provider: string; source: string;
  enabled: boolean; always_on: boolean; unit: string | null;
  quote: { bid: number; ask: number; ts: string; age_seconds: number; provider: string } | null;
  change: { change: number; change_pct: number } | null;
  h1: { freshness: { status: string; age_seconds?: number | null } & Record<string, unknown>; bars: number } | null;
  latest_decision: { decision: string; at: string; approved: boolean; run_id: string } | null;
  running: boolean;
};
export type MarketsOverview = {
  markets: MarketRow[];
  providers: Record<string, ProviderStatus | null>;
  now: string;
};
export type Mt5Check = {
  reachable: boolean; error?: string;
  health?: { ok: boolean; error: string | null; connected: boolean; server: string | null; account_type: string | null;
    company: string | null; clock: { mode: string; offset_hours: number; detected_at: string | null; how: string } };
  symbols?: Record<string, string | null>;
};
