import type {
  ChartResponse,
  HealthResponse,
  MarketStatusResponse,
  RefreshResponse,
  ScannerResponse,
  SettingsPayload,
  SortMode,
  StockDetailResponse,
  Timeframe,
  Universe,
} from "./types";

const API_BASE = (process.env.NEXT_PUBLIC_API_BASE_URL || "").replace(/\/$/, "");

async function fetchJson<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(`${API_BASE}${path}`, {
    ...init,
    cache: "no-store",
    headers: {
      "Content-Type": "application/json",
      ...(init?.headers || {}),
    },
  });
  if (!res.ok) {
    let detail = `Request failed (${res.status})`;
    try {
      const err = await res.json();
      if (err?.detail) detail = String(err.detail);
    } catch {
      // keep default error
    }
    throw new Error(detail);
  }
  return res.json() as Promise<T>;
}

export function getHealth(): Promise<HealthResponse> {
  return fetchJson<HealthResponse>("/api/health");
}

export function getMarketStatus(): Promise<MarketStatusResponse> {
  return fetchJson<MarketStatusResponse>("/api/market-status");
}

export function getSettings(): Promise<SettingsPayload> {
  return fetchJson<SettingsPayload>("/api/settings");
}

export function getScanner(params: {
  timeframe: Timeframe;
  universe: Universe;
  sort: SortMode;
  signal?: string;
  minPrice?: number;
  maxPrice?: number;
  search?: string;
}): Promise<ScannerResponse> {
  const qs = new URLSearchParams({
    timeframe: params.timeframe,
    universe: params.universe,
    sort: params.sort,
  });
  if (params.signal && params.signal !== "ALL") qs.set("signal", params.signal);
  if (params.minPrice !== undefined) qs.set("min_price", String(params.minPrice));
  if (params.maxPrice !== undefined) qs.set("max_price", String(params.maxPrice));
  if (params.search && params.search.trim()) qs.set("search", params.search.trim());
  return fetchJson<ScannerResponse>(`/api/scanner?${qs.toString()}`);
}

export function getStockDetail(symbol: string, timeframe: Timeframe): Promise<StockDetailResponse> {
  return fetchJson<StockDetailResponse>(`/api/stock/${encodeURIComponent(symbol)}?timeframe=${timeframe}`);
}

export function getChartData(symbol: string, timeframe: Timeframe): Promise<ChartResponse> {
  return fetchJson<ChartResponse>(`/api/chart/${encodeURIComponent(symbol)}?timeframe=${timeframe}`);
}

export function triggerAdminRefresh(timeframe: Timeframe, adminKey?: string): Promise<RefreshResponse> {
  const headers: Record<string, string> = {};
  if (adminKey && adminKey.trim()) {
    headers["X-Admin-Key"] = adminKey.trim();
  }
  return fetchJson<RefreshResponse>(`/api/admin/refresh?timeframe=${timeframe}&force=true`, {
    method: "POST",
    headers,
  });
}
