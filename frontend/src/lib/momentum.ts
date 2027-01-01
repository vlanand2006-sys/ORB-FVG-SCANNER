import type {
  ChartCandle,
  ChartMarker,
  ChartResponse,
  ChartZone,
  FreshnessLabel,
  Timeframe,
  Universe,
} from "./types";

export type MomentumSort =
  | "freshest"
  | "rvol"
  | "expansion"
  | "pct_change"
  | "pullback"
  | "nearest_orb";

export type ExpansionStage =
  | "FRESH_EXPANSION"
  | "EXPANSION_CONTINUATION"
  | "FVG_PULLBACK"
  | "EXTENDED"
  | "FAILED_EXPANSION"
  | "NONE";

export interface MomentumRow {
  symbol: string;
  yahoo_symbol: string;
  company_name: string;
  mc_rank: number | null;
  price: number | null;
  pct_change: number | null;
  in_nifty500: boolean;
  in_nifty100: boolean;
  in_current_source: boolean;
  orb_high: number | null;
  orb_low: number | null;
  orb_direction: string;
  breakout_level: number | null;
  breakout_time: string | null;
  expansion_time: string | null;
  rvol: number | null;
  expansion_rvol: number | null;
  atr: number | null;
  atr_expansion_ratio: number | null;
  expansion_body_atr: number | null;
  close_location: number | null;
  vwap: number | null;
  vwap_status: string;
  fvg_status: string;
  fvg_top: number | null;
  fvg_bottom: number | null;
  expansion_stage: ExpansionStage | string;
  stage_reason: string | null;
  distance_from_orb: number | null;
  distance_from_orb_pct: number | null;
  distance_from_orb_atr: number | null;
  bars_since_breakout: number | null;
  last_candle_time: string | null;
  freshness_label: FreshnessLabel;
  data_delay_seconds: number | null;
  is_actionable_live: boolean;
}

export interface MomentumCounts {
  total: number;
  fresh_expansion: number;
  bullish_expansion: number;
  bearish_expansion: number;
  continuation: number;
  pullback: number;
  extended: number;
  failed: number;
  stale: number;
}

export interface MomentumResponse {
  session_date: string | null;
  timeframe: Timeframe;
  universe: Universe;
  sort: MomentumSort;
  market_status: string;
  freshness_label: FreshnessLabel;
  data_delay_seconds: number | null;
  last_fetch_time: string | null;
  last_candle_time: string | null;
  scan_interval_seconds: number;
  worker_status: string | null;
  stale_warning: boolean;
  warnings: string[];
  counts: MomentumCounts;
  config: Record<string, number | boolean>;
  rows: MomentumRow[];
  disclaimer: string;
}

export interface MomentumChartResponse {
  symbol: string;
  yahoo_symbol: string;
  company_name: string;
  timeframe: Timeframe;
  session_date: string | null;
  orb_high: number | null;
  orb_low: number | null;
  orb_direction: string;
  expansion_stage: string;
  stage_reason: string | null;
  rvol: number | null;
  atr_expansion_ratio: number | null;
  vwap: number | null;
  vwap_status: string;
  distance_from_orb_pct: number | null;
  distance_from_orb_atr: number | null;
  last_candle_time: string | null;
  freshness_label: FreshnessLabel;
  data_delay_seconds: number | null;
  is_actionable_live: boolean;
  data_stale: boolean;
  warning: string | null;
  candles: ChartCandle[];
  markers: ChartMarker[];
  zones: ChartZone[];
}

const API_BASE = (process.env.NEXT_PUBLIC_API_BASE_URL || "").replace(/\/$/, "");

async function fetchJson<T>(path: string): Promise<T> {
  const res = await fetch(`${API_BASE}${path}`, {
    cache: "no-store",
    headers: { "Content-Type": "application/json" },
  });
  if (!res.ok) {
    let detail = `Request failed (${res.status})`;
    try {
      const err = await res.json();
      if (err?.detail) detail = String(err.detail);
    } catch {
      // keep default
    }
    throw new Error(detail);
  }
  return res.json() as Promise<T>;
}

export function getMomentumScanner(params: {
  timeframe: Timeframe;
  universe: Universe;
  sort: MomentumSort;
  stage?: string;
  search?: string;
}): Promise<MomentumResponse> {
  const qs = new URLSearchParams({
    timeframe: params.timeframe,
    universe: params.universe,
    sort: params.sort,
  });
  if (params.stage && params.stage !== "ALL") qs.set("stage", params.stage);
  if (params.search && params.search.trim()) qs.set("search", params.search.trim());
  return fetchJson<MomentumResponse>(`/api/momentum?${qs.toString()}`);
}

export function getMomentumChart(
  symbol: string,
  timeframe: Timeframe
): Promise<MomentumChartResponse> {
  return fetchJson<MomentumChartResponse>(
    `/api/momentum/chart/${encodeURIComponent(symbol)}?timeframe=${timeframe}`
  );
}

/** Adapt MomentumChartResponse to the shared CandlestickChart component's props. */
export function toSharedChartData(m: MomentumChartResponse): ChartResponse {
  return {
    symbol: m.symbol,
    yahoo_symbol: m.yahoo_symbol,
    company_name: m.company_name,
    timeframe: m.timeframe,
    session_date: m.session_date,
    orb_high: m.orb_high,
    orb_low: m.orb_low,
    signal: m.expansion_stage,
    signal_mode: m.freshness_label === "LIVE" ? "LIVE" : "STALE",
    freshness_label: m.freshness_label,
    data_delay_seconds: m.data_delay_seconds,
    is_actionable_live: m.is_actionable_live,
    status_reason: m.stage_reason,
    reference_price: null,
    stop_loss: null,
    target: null,
    ref_quantity: null,
    rvol: m.rvol,
    vwap: m.vwap,
    last_candle_time: m.last_candle_time,
    data_stale: m.data_stale,
    warning: m.warning,
    candles: m.candles,
    markers: m.markers,
    zones: m.zones,
  };
}
