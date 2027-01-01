export type Timeframe = "1m" | "5m" | "15m";
export type Universe = "NIFTY500" | "NIFTY100";
export type SortMode = "rank" | "fvg_priority" | "completion" | "rvol" | "pct_change";
export type SignalMode = "LIVE" | "HISTORICAL" | "STALE";
export type FreshnessLabel = "LIVE" | "DELAYED" | "STALE";
export type SignalType = "BUY" | "SELL" | "WAITING" | "REJECTED" | "EXPIRED";

export interface HealthResponse {
  status: string;
  database_ok: boolean;
  timestamp_ist: string;
  worker_status: string | null;
  worker_last_heartbeat: string | null;
  version: string;
}

export interface MarketStatusResponse {
  status: string;
  is_open: boolean;
  timezone: string;
  current_time_ist: string;
  session_date: string;
  opening_range: string;
  entry_window: string;
  exit_window: string;
  data_disclaimer: string;
}

export interface SettingsPayload {
  default_timeframe: Timeframe;
  min_price: number;
  max_price: number;
  use_vwap: boolean;
  use_vol: boolean;
  vol_mult: number;
  max_wait_candles: number;
  risk_reward: number;
  risk_pct: number;
  initial_capital: number;
  admin_protected: boolean;
}

export interface ScannerRow {
  symbol: string;
  yahoo_symbol: string;
  company_name: string;
  mc_rank: number | null;
  price: number | null;
  pct_change: number | null;
  volume: number | null;
  volume_multiple: number | null;
  in_current_source: boolean;
  in_nifty500: boolean;
  in_nifty100: boolean;
  orb_high: number | null;
  orb_low: number | null;
  orb_complete: boolean;
  orb_breakout: string;
  fvg_state: string;
  retest_state: string;
  volume_confirm: string;
  signal: SignalType | string;
  signal_mode: SignalMode;
  freshness_label: FreshnessLabel;
  data_delay_seconds: number | null;
  is_actionable_live: boolean;
  status_reason: string | null;
  breakout_time: string | null;
  fvg_confirm_time: string | null;
  retest_time: string | null;
  fvg_top: number | null;
  fvg_bottom: number | null;
  rvol: number | null;
  vwap: number | null;
  reference_price: number | null;
  stop_loss: number | null;
  target: number | null;
  ref_quantity: number | null;
  traded: boolean;
  eod_closed: boolean;
  last_candle_time: string | null;
  data_stale: boolean;
  data_error: string | null;
  updated_at: string;
}

export interface ScannerCounts {
  total: number;
  buy: number;
  sell: number;
  waiting: number;
  rejected: number;
  expired: number;
  stale: number;
  historical_signals: number;
}

export interface ScannerResponse {
  session_date: string | null;
  timeframe: Timeframe;
  universe: Universe;
  sort: SortMode;
  last_updated: string | null;
  last_fetch_time: string | null;
  last_candle_time: string | null;
  data_delay_seconds: number | null;
  freshness_label: FreshnessLabel;
  scan_interval_seconds: number;
  worker_status: string | null;
  market_status: string;
  stale_warning: boolean;
  warnings: string[];
  counts: ScannerCounts;
  price_range: [number, number];
  rows: ScannerRow[];
  disclaimer: string;
}

export interface FvgZoneDetail {
  direction: string;
  breakout_time: string;
  confirm_time: string;
  retest_time: string | null;
  fvg_top: number;
  fvg_bottom: number;
  stop_level: number;
  rvol: number | null;
  status: string;
  reason: string | null;
}

export interface StockDetailResponse {
  row: ScannerRow;
  fvg_zones: FvgZoneDetail[];
  confirmed_signal: {
    signal: string;
    direction: string;
    breakout_time: string | null;
    fvg_confirm_time: string | null;
    retest_time: string;
    reference_price: number;
    stop_loss: number;
    target: number;
    risk_per_share: number;
    ref_quantity: number;
    rvol: number | null;
    vwap: number | null;
  } | null;
  settings: SettingsPayload;
}

export interface ChartCandle {
  time: number;
  iso_time: string;
  open: number;
  high: number;
  low: number;
  close: number;
  volume: number | null;
  vwap: number | null;
  orb_high: number | null;
  orb_low: number | null;
}

export interface ChartMarker {
  time: number;
  position: "aboveBar" | "belowBar" | "inBar";
  color: string;
  shape: "circle" | "square" | "arrowUp" | "arrowDown";
  text: string;
  event_type: string;
}

export interface ChartZone {
  direction: string;
  start_time: number;
  end_time: number;
  top: number;
  bottom: number;
  status: string;
  reason: string | null;
}

export interface ChartResponse {
  symbol: string;
  yahoo_symbol: string;
  company_name: string;
  timeframe: Timeframe;
  session_date: string | null;
  orb_high: number | null;
  orb_low: number | null;
  signal: string;
  signal_mode: SignalMode;
  freshness_label: FreshnessLabel;
  data_delay_seconds: number | null;
  is_actionable_live: boolean;
  status_reason: string | null;
  reference_price: number | null;
  stop_loss: number | null;
  target: number | null;
  ref_quantity: number | null;
  rvol: number | null;
  vwap: number | null;
  last_candle_time: string | null;
  data_stale: boolean;
  warning: string | null;
  candles: ChartCandle[];
  markers: ChartMarker[];
  zones: ChartZone[];
}

export interface RefreshResponse {
  ok: boolean;
  timeframe: Timeframe;
  session_date: string;
  discovered_count: number;
  scanned_count: number;
  buy_count: number;
  sell_count: number;
  warnings: string[];
  duration_ms: number;
}
