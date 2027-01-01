"use client";

import { useCallback, useEffect, useState } from "react";
import { AlertTriangle, ShieldAlert, Zap, Layers } from "lucide-react";
import { getScanner, triggerAdminRefresh } from "@/lib/api";
import {
  getMomentumScanner,
  type MomentumResponse,
  type MomentumRow,
  type MomentumSort,
} from "@/lib/momentum";
import { formatDelaySeconds, formatINR } from "@/lib/format";
import type { ScannerResponse, ScannerRow, SortMode, Timeframe, Universe } from "@/lib/types";
import { Header } from "@/components/Header";
import { ScreenerTable } from "@/components/ScreenerTable";
import { StockDetailPanel } from "@/components/StockDetailPanel";
import { SummaryStrip } from "@/components/SummaryStrip";
import { MomentumSummaryStrip } from "@/components/MomentumSummaryStrip";
import { MomentumTable } from "@/components/MomentumTable";
import { MomentumPanel } from "@/components/MomentumPanel";

type ActiveTab = "retest" | "momentum";

export default function ScreenerPage() {
  const [activeTab, setActiveTab] = useState<ActiveTab>("retest");
  const [timeframe, setTimeframe] = useState<Timeframe>("5m");
  const [universe, setUniverse] = useState<Universe>("NIFTY500");

  // Existing ORB + FVG Retest tab state (unchanged)
  const [sort, setSort] = useState<SortMode>("rank");
  const [signalFilter, setSignalFilter] = useState<string>("ALL");
  const [search, setSearch] = useState<string>("");
  const [data, setData] = useState<ScannerResponse | null>(null);
  const [selectedSymbol, setSelectedSymbol] = useState<string | null>(null);
  const [loading, setLoading] = useState<boolean>(true);
  const [error, setError] = useState<string | null>(null);
  const [refreshNote, setRefreshNote] = useState<string | null>(null);

  // New ORB Momentum Expansion tab state
  const [mSort, setMSort] = useState<MomentumSort>("freshest");
  const [mStage, setMStage] = useState<string>("ALL");
  const [mSearch, setMSearch] = useState<string>("");
  const [mData, setMData] = useState<MomentumResponse | null>(null);
  const [mSelectedSymbol, setMSelectedSymbol] = useState<string | null>(null);
  const [mLoading, setMLoading] = useState<boolean>(false);
  const [mError, setMError] = useState<string | null>(null);

  const loadScanner = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const res = await getScanner({
        timeframe,
        universe,
        sort,
        signal: signalFilter,
        search,
      });
      setData(res);
      setSelectedSymbol((prev) => {
        if (prev && res.rows.some((r) => r.symbol === prev)) return prev;
        return res.rows[0]?.symbol ?? null;
      });
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load screener data");
    } finally {
      setLoading(false);
    }
  }, [timeframe, universe, sort, signalFilter, search]);

  const loadMomentum = useCallback(async () => {
    setMLoading(true);
    setMError(null);
    try {
      const res = await getMomentumScanner({
        timeframe,
        universe,
        sort: mSort,
        stage: mStage,
        search: mSearch,
      });
      setMData(res);
      setMSelectedSymbol((prev) => {
        if (prev && res.rows.some((r) => r.symbol === prev)) return prev;
        return res.rows[0]?.symbol ?? null;
      });
    } catch (err) {
      setMError(err instanceof Error ? err.message : "Failed to load momentum expansion data");
    } finally {
      setMLoading(false);
    }
  }, [timeframe, universe, mSort, mStage, mSearch]);

  useEffect(() => {
    loadScanner();
  }, [loadScanner]);

  useEffect(() => {
    if (activeTab === "momentum") {
      loadMomentum();
    }
  }, [activeTab, loadMomentum]);

  // Auto-poll active tab every 20 seconds so fresh worker results appear automatically
  useEffect(() => {
    const id = window.setInterval(() => {
      if (activeTab === "retest") {
        loadScanner();
      } else {
        loadMomentum();
      }
    }, 20000);
    return () => window.clearInterval(id);
  }, [activeTab, loadScanner, loadMomentum]);

  const handleRefresh = async () => {
    setRefreshNote(null);
    if (activeTab === "momentum") {
      await loadMomentum();
      setRefreshNote("Momentum Expansion refreshed from latest completed candles.");
      return;
    }
    setLoading(true);
    setError(null);
    try {
      const refreshRes = await triggerAdminRefresh(timeframe);
      setRefreshNote(
        `Refreshed ${refreshRes.scanned_count} symbols (${refreshRes.buy_count} BUY, ${refreshRes.sell_count} SELL) in ${(refreshRes.duration_ms / 1000).toFixed(1)}s.`
      );
    } catch {
      setRefreshNote("Reloaded latest persisted scanner snapshot.");
    } finally {
      await loadScanner();
    }
  };

  const activeHeaderSource = activeTab === "momentum" ? mData : data;
  const selectedRow: ScannerRow | null =
    data?.rows.find((r) => r.symbol === selectedSymbol) ?? null;
  const selectedMRow: MomentumRow | null =
    mData?.rows.find((r) => r.symbol === mSelectedSymbol) ?? null;

  return (
    <div className="min-h-screen bg-[#070b12]">
      <Header
        marketStatus={activeHeaderSource?.market_status ?? data?.market_status ?? "CLOSED"}
        lastFetchTime={activeHeaderSource?.last_fetch_time ?? data?.last_updated ?? null}
        lastCandleTime={activeHeaderSource?.last_candle_time ?? null}
        dataDelaySeconds={activeHeaderSource?.data_delay_seconds ?? null}
        freshnessLabel={activeHeaderSource?.freshness_label ?? "STALE"}
        timeframe={timeframe}
        universe={universe}
        loading={activeTab === "momentum" ? mLoading : loading}
        onTimeframeChange={(tf) => setTimeframe(tf)}
        onUniverseChange={(u) => setUniverse(u)}
        onRefresh={handleRefresh}
      />

      <main className="mx-auto max-w-[1600px] space-y-4 px-4 py-4 sm:px-6">
        {/* Scanner Mode Tabs */}
        <div
          className="inline-flex rounded-xl border border-slate-800/90 bg-[#0d1420] p-1"
          role="tablist"
          aria-label="Scanner modules"
        >
          <button
            type="button"
            role="tab"
            aria-selected={activeTab === "retest"}
            onClick={() => setActiveTab("retest")}
            className={`inline-flex items-center gap-2 rounded-lg px-4 py-2 text-xs font-semibold transition ${
              activeTab === "retest"
                ? "bg-emerald-600/20 text-emerald-300 ring-1 ring-emerald-500/40"
                : "text-slate-400 hover:text-slate-200"
            }`}
          >
            <Layers className="h-3.5 w-3.5" />
            ORB + FVG Retest
          </button>
          <button
            type="button"
            role="tab"
            aria-selected={activeTab === "momentum"}
            onClick={() => setActiveTab("momentum")}
            className={`inline-flex items-center gap-2 rounded-lg px-4 py-2 text-xs font-semibold transition ${
              activeTab === "momentum"
                ? "bg-cyan-600/20 text-cyan-300 ring-1 ring-cyan-500/40"
                : "text-slate-400 hover:text-slate-200"
            }`}
          >
            <Zap className="h-3.5 w-3.5" />
            Momentum Expansion
          </button>
        </div>

        {/* Tab 1: Existing ORB + FVG Retest (unchanged) */}
        {activeTab === "retest" && (
          <>
            {data && (data.stale_warning || data.warnings.length > 0) && (
              <div className="flex items-start gap-2.5 rounded-xl border border-amber-500/30 bg-amber-500/10 px-4 py-2.5 text-xs text-amber-200">
                <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-amber-400" />
                <div className="space-y-0.5">
                  {data.warnings.map((w, idx) => (
                    <p key={idx}>{w}</p>
                  ))}
                  {!data.warnings.length && data.stale_warning && (
                    <p>Data may be stale. Yahoo Finance intraday candles are not guaranteed real-time.</p>
                  )}
                </div>
              </div>
            )}

            {error && (
              <div className="flex items-center gap-2 rounded-xl border border-rose-500/35 bg-rose-500/10 px-4 py-2.5 text-xs text-rose-200">
                <ShieldAlert className="h-4 w-4 shrink-0 text-rose-400" />
                <span>{error}</span>
              </div>
            )}

            {refreshNote && !error && (
              <div className="rounded-lg border border-emerald-500/20 bg-emerald-500/5 px-3 py-1.5 text-[11px] text-emerald-300">
                {refreshNote}
              </div>
            )}

            <SummaryStrip
              counts={
                data?.counts ?? {
                  total: 0,
                  buy: 0,
                  sell: 0,
                  waiting: 0,
                  rejected: 0,
                  expired: 0,
                  stale: 0,
                  historical_signals: 0,
                }
              }
              activeFilter={signalFilter}
              onFilterChange={setSignalFilter}
            />

            {data && (
              <div className="flex flex-wrap items-center justify-between gap-2 text-[11px] text-slate-400">
                <div className="flex flex-wrap items-center gap-3">
                  <span>
                    Session: <strong className="font-mono text-slate-200">{data.session_date ?? "—"}</strong>
                  </span>
                  <span>
                    Price filter:{" "}
                    <strong className="font-mono text-slate-200">
                      {formatINR(data.price_range[0], 0)} – {formatINR(data.price_range[1], 0)}
                    </strong>
                  </span>
                  <span>
                    Showing <strong className="font-mono text-slate-200">{data.rows.length}</strong> of{" "}
                    <strong className="font-mono text-slate-200">{data.counts.total}</strong> stocks
                  </span>
                  <span>
                    Delay:{" "}
                    <strong className="font-mono text-slate-200">
                      {formatDelaySeconds(data.data_delay_seconds)}
                    </strong>
                  </span>
                  <span>
                    Worker:{" "}
                    <strong className="font-mono text-slate-200">
                      {data.worker_status ?? "UNKNOWN"}
                    </strong>{" "}
                    ({data.scan_interval_seconds}s)
                  </span>
                </div>
                <span className="text-[10px] text-slate-500">
                  Auto-sync every 20s · Completed candles only · Informational signals only
                </span>
              </div>
            )}

            <div
              className={`grid gap-4 ${
                selectedRow ? "xl:grid-cols-[minmax(0,1.35fr)_minmax(380px,0.95fr)]" : "grid-cols-1"
              }`}
            >
              <ScreenerTable
                rows={data?.rows ?? []}
                selectedSymbol={selectedSymbol}
                sort={sort}
                search={search}
                timeframe={timeframe}
                onSortChange={setSort}
                onSearchChange={setSearch}
                onSelect={(row) => setSelectedSymbol(row.symbol)}
              />

              {selectedRow && (
                <div className="xl:sticky xl:top-20 xl:self-start">
                  <StockDetailPanel
                    row={selectedRow}
                    timeframe={timeframe}
                    onClose={() => setSelectedSymbol(null)}
                  />
                </div>
              )}
            </div>
          </>
        )}

        {/* Tab 2: New ORB Momentum Expansion Scanner */}
        {activeTab === "momentum" && (
          <>
            {mData && (mData.stale_warning || mData.warnings.length > 0) && (
              <div className="flex items-start gap-2.5 rounded-xl border border-amber-500/30 bg-amber-500/10 px-4 py-2.5 text-xs text-amber-200">
                <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-amber-400" />
                <div className="space-y-0.5">
                  {mData.warnings.map((w, idx) => (
                    <p key={idx}>{w}</p>
                  ))}
                </div>
              </div>
            )}

            {mError && (
              <div className="flex items-center gap-2 rounded-xl border border-rose-500/35 bg-rose-500/10 px-4 py-2.5 text-xs text-rose-200">
                <ShieldAlert className="h-4 w-4 shrink-0 text-rose-400" />
                <span>{mError}</span>
              </div>
            )}

            {refreshNote && !mError && (
              <div className="rounded-lg border border-cyan-500/20 bg-cyan-500/5 px-3 py-1.5 text-[11px] text-cyan-300">
                {refreshNote}
              </div>
            )}

            <MomentumSummaryStrip
              counts={
                mData?.counts ?? {
                  total: 0,
                  fresh_expansion: 0,
                  bullish_expansion: 0,
                  bearish_expansion: 0,
                  continuation: 0,
                  pullback: 0,
                  extended: 0,
                  failed: 0,
                  stale: 0,
                }
              }
              activeStage={mStage}
              onStageChange={setMStage}
            />

            {mData && (
              <div className="flex flex-wrap items-center justify-between gap-2 text-[11px] text-slate-400">
                <div className="flex flex-wrap items-center gap-3">
                  <span>
                    Session: <strong className="font-mono text-slate-200">{mData.session_date ?? "—"}</strong>
                  </span>
                  <span>
                    Rules:{" "}
                    <strong className="font-mono text-slate-200">
                      RVOL ≥ {mData.config.min_rvol}× · Body ≥ {mData.config.min_body_atr_ratio}× ATR(14) · Upper/Lower 25% · VWAP
                    </strong>
                  </span>
                  <span>
                    Showing <strong className="font-mono text-slate-200">{mData.rows.length}</strong> of{" "}
                    <strong className="font-mono text-slate-200">{mData.counts.total}</strong> stocks
                  </span>
                </div>
                <span className="text-[10px] text-slate-500">
                  Separate module · Completed candles only · Informational only
                </span>
              </div>
            )}

            <div
              className={`grid gap-4 ${
                selectedMRow ? "2xl:grid-cols-[minmax(0,1.55fr)_minmax(420px,0.8fr)]" : "grid-cols-1"
              }`}
            >
              <MomentumTable
                rows={mData?.rows ?? []}
                selectedSymbol={mSelectedSymbol}
                sort={mSort}
                search={mSearch}
                loading={mLoading}
                onSortChange={setMSort}
                onSearchChange={setMSearch}
                onSelect={(row) => setMSelectedSymbol(row.symbol)}
              />

              {selectedMRow && (
                <div className="2xl:sticky 2xl:top-20 2xl:self-start">
                  <MomentumPanel
                    row={selectedMRow}
                    timeframe={timeframe}
                    onClose={() => setMSelectedSymbol(null)}
                  />
                </div>
              )}
            </div>
          </>
        )}

        <footer className="border-t border-slate-800/70 pt-3 pb-6 text-center text-[11px] text-slate-500">
          {activeHeaderSource?.disclaimer ||
            "Signals, reference prices, stop losses, and targets are for informational screening only — not executable fills or trading advice. No broker integration."}
        </footer>
      </main>
    </div>
  );
}
