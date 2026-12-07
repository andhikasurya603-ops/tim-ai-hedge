export type Market = "IDX" | "US" | "CRYPTO";
export type TabId = "radar" | "screener" | "portofolio" | "intel" | "rapor";

export interface CandidateLevels {
  entry_low: number;
  entry_high: number;
  sl: number;
  tp1: number;
  tp2: number;
  rr: number;
  atr?: number;
}

export interface ScreenerCandidate {
  symbol: string;
  market: Market;
  tier: string;
  name?: string;
  venues?: string[];
  quote_ccy?: "IDR" | "USD";
  strategy: string;
  style?: string;
  score: number;
  levels: CandidateLevels;
  metrics: Record<string, unknown>;
  fund?: Record<string, unknown> | null;
}

export interface RrgItem {
  symbol?: string;
  name: string;
  market?: Market;
  quadrant: "Memimpin" | "Melemah" | "Tertinggal" | "Membaik" | string;
  rs_ratio: number;
  rs_momentum: number;
  rel5?: number;
  score?: number;
  trail?: { rs_ratio: number; rs_momentum: number }[];
}

export interface NearMissItem {
  symbol: string;
  market: Market;
  tier: string;
  strategy: string;
  close: number;
  reason: string;
  score: number;
}

export interface HunterPresetMeta {
  id: string;
  name: string;
  icon: string;
  horizon?: string;
  schedule?: "24h" | "market_open" | string;
  description?: string;
}

export interface HunterCatalogItem {
  key: string;
  label: string;
  unit?: string;
}

export interface HunterHitItem {
  hunter_id: string;
  hunter_name: string;
  icon: string;
  symbol: string;
  market: Market;
  tier: string;
  name?: string;
  score: number;
  reason: string;
  schedule?: "24h" | "market_open" | string;
  metrics: Record<string, unknown>;
}

export interface HunterSnapshot {
  updated_at?: string;
  source?: string;
  market_open?: boolean;
  universe_count?: number;
  auto_rec_min_score?: number;
  auto_rec_symbols?: string[];
  presets?: HunterPresetMeta[];
  catalog?: HunterCatalogItem[];
  hits: HunterHitItem[];
  universe_metrics?: Record<string, unknown>[];
}

export interface CustomScreenerRule {
  metric: string;
  op: ">" | ">=" | "<" | "<=" | "==";
  value?: number;
  value_metric?: string;
  scale?: number;
}

export interface CustomScreenerDef {
  id: string;
  name: string;
  enabled: boolean;
  alert_telegram: boolean;
  schedule?: "24h" | "market_open";
  rules: CustomScreenerRule[];
}

export interface ScreenerSnapshot {
  updated_at?: string;
  source?: string;
  last_curated?: { market?: Market; strategy?: string; symbols?: string[]; notes?: string };
  candidates: ScreenerCandidate[];
  near_misses?: NearMissItem[];
  breadth?: Record<string, { ema20_pct?: number; ema50_pct?: number; nh_nl?: number; regime?: string }>;
  hmm_regimes?: Record<string, { state?: string; label?: string; prob?: number }>;
  rotation?: Record<string, RrgItem[]>;
}

export interface Recommendation {
  id: string;
  market: Market;
  symbol: string;
  tier: string;
  style: string;
  origin?: "morning" | "cek" | "screen" | string;
  quote_ccy: "IDR" | "USD";
  fx_at_entry: number;
  entry_low: number;
  entry_high: number;
  sl: number;
  tp1: number;
  tp2: number;
  rr: number;
  atr: number;
  conviction: number;
  status: string;
  status_at?: string;
  stop_current: number;
  last_price: number | null;
  high_since?: number | null;
  fill_price?: number | null;
  filled_at?: string | null;
  force_exit_reason?: string | null;
  risk_pct?: number;
  venues?: string[];
  sources?: string[];
  price_source?: string | null;
  thesis?: string | null;
  thesis_summary?: string | null;
  bull?: string | null;
  bear?: string | null;
  created_at: string;
  expires_at?: string;
  reasons?: Record<string, unknown> | null;
}

export interface Position {
  id: string;
  source: "user" | "sim" | string;
  rec_id?: string | null;
  symbol: string;
  market: Market;
  tier?: string | null;
  qty: number;
  qty_open: number;
  entry_price: number;
  exit_price?: number | null;
  quote_ccy: "IDR" | "USD";
  fx_at_entry: number;
  status: "aktif" | "ditutup" | string;
  stop_current: number | null;
  tp1_target?: number | null;
  tp2_target?: number | null;
  tp1_hit?: boolean;
  last_price: number | null;
  realized_pnl: number;
  opened_at: string;
  closed_at?: string | null;
}

export interface EventRow {
  id: string;
  type?: string;
  market?: Market;
  symbol?: string;
  summary?: string;
  message?: string;
  created_at: string;
}

export interface IntelItem {
  id: string;
  title: string;
  kind?: string;
  source?: string;
  source_name?: string;
  source_market?: Market | null;
  source_url?: string;
  url?: string;
  market?: Market | "GLOBAL";
  symbol?: string | null;
  assets?: { market: Market; symbol: string }[];
  importance?: "rendah" | "sedang" | "tinggi" | string;
  sentiment?: "positif" | "netral" | "negatif" | string;
  direction?: string;
  summary?: string;
  ai_analysis?: {
    direction?: string;
    reason?: string;
    scope?: string;
    impact_label?: string;
  } | null;
  published_at: string;
}

export interface CheckHistoryItem {
  id: string;
  symbol: string;
  market: Market;
  tier?: string;
  style?: string;
  decision?: string;
  stance?: string;
  conviction?: number | null;
  levels?: CandidateLevels | null;
  entry_low?: number | null;
  entry_high?: number | null;
  sl?: number | null;
  tp1?: number | null;
  tp2?: number | null;
  rr?: number | null;
  win_prob_pct?: number | null;
  thesis?: string | null;
  bull?: string | null;
  bear?: string | null;
  bull_case?: string | null;
  bear_case?: string | null;
  summary?: Record<string, unknown> | null;
  created_at: string;
}

export interface ThesisInvalidationRule {
  kind?: string;
  description?: string;
  params?: Record<string, unknown>;
}

export interface ThesisRow {
  id?: string;
  market: Market;
  symbol: string;
  version?: number;
  stance?: string;
  conviction?: number;
  status?: string;
  invalidation?: Array<string | ThesisInvalidationRule>;
  body?: {
    story?: string;
    catalysts?: string[];
    risks?: string[];
    sources?: string[];
    bull?: string;
    bear?: string;
    invalidations?: string[];
  };
  updated_at: string;
}

export interface ThesisHistoryRow {
  id: string;
  market: Market;
  symbol: string;
  version?: number;
  note?: string;
  change_reason?: string | null;
  prev_stance?: string;
  new_stance?: string;
  at?: string;
  created_at?: string;
}

export interface CatalystRow {
  id: string | number;
  market: Market;
  symbol?: string | null;
  kind?: string;
  title: string;
  impact?: string;
  date?: string;
  event_date?: string;
  source_url?: string | null;
}

export interface EquitySnapshot {
  date: string;
  equity_idr?: number;
  sim_equity?: number;
  user_value?: number | null;
  ihsg_idx?: number | null;
  sp500_idx?: number | null;
  drawdown_pct?: number | null;
}

export interface RuleProposal {
  id: string;
  title?: string;
  rationale?: string;
  diff_summary?: string;
  params_diff?: Record<string, unknown>;
  expected_impact?: string;
  backtest?: Record<string, unknown> | null;
  status: "menunggu" | "disetujui" | "ditolak" | "kedaluwarsa" | string;
  created_at: string;
}

export interface PortfolioRiskSnapshot {
  updated_at?: string;
  symbols?: string[];
  corr_matrix?: number[][];
  hrp_weights?: Record<string, number>;
  current_weights?: Record<string, number>;
  sharpe?: number;
  sortino?: number;
  calmar?: number;
  tail_ratio?: number;
  win_rate_pct?: number;
  expectancy_r?: number;
  avg_slippage_bps?: number;
  top_agents?: { agent: string; hit_rate_pct: number; weight: number }[];
  conviction_stats?: { tier: string; count: number; win_rate_pct: number; avg_r: number }[];
}

export interface DashboardSummary {
  capital_idr: number;
  open_count: number;
  closed_count: number;
  open_exposure_idr: number;
  open_risk_idr: number;
  open_risk_pct: number;
  max_risk_pct: number;
  micin_exposure_idr: number;
  unrealized_pnl_idr: number;
  realized_pnl_idr: number;
}

export interface DashboardPayload {
  mode: "live" | "preview";
  generated_at: string;
  usd_idr: number;
  user?: { email?: string | null };
  summary: DashboardSummary;
  settings: {
    capital?: number;
    watchlist?: [Market, string][];
    screener_snapshot?: ScreenerSnapshot;
    hunter_snapshot?: HunterSnapshot;
    custom_screeners?: CustomScreenerDef[];
    portfolio_risk?: PortfolioRiskSnapshot;
    macro_view?: { stance?: string; summary?: string; fear_greed?: number; btc_dom_pct?: number; updated_at?: string };
    deepseek_cost?: { month_rp?: number; target_rp?: number; cap_rp?: number; calls_month?: number };
    deepseek_spend?: { bulan?: string; rp?: number; calls?: number };
    deepseek_cap?: { target_rp?: number; maks_rp?: number };
    monitor_heartbeat?: string;
    system_health?: { monitor_ok?: boolean; last_heartbeat?: string; jobs?: { name: string; status: string; age_min: number }[] };
    [k: string]: unknown;
  };
  recommendations: Recommendation[];
  positions: Position[];
  events: EventRow[];
  intel_items: IntelItem[];
  theses: ThesisRow[];
  thesis_history: ThesisHistoryRow[];
  catalysts: CatalystRow[];
  check_history: CheckHistoryItem[];
  equity_snapshots: EquitySnapshot[];
  runs: Record<string, unknown>[];
  rule_proposals: RuleProposal[];
}

export interface CandlePoint {
  time: number;
  open: number;
  high: number;
  low: number;
  close: number;
  volume: number;
}

export interface CandleSeriesResponse {
  symbol: string;
  market: Market;
  range: string;
  interval: string;
  live?: boolean;
  source?: string;
  candles: CandlePoint[];
  ema20: { time: number; value: number }[];
  ema50: { time: number; value: number }[];
}

export interface ActionResult {
  ok: boolean;
  message: string;
  warnings?: string[];
}
