"use client";

import { Activity, Clock, RefreshCw } from "lucide-react";
import { formatDelaySeconds, formatISTTime, formatMarketStatus } from "@/lib/format";
import type { FreshnessLabel, Timeframe, Universe } from "@/lib/types";

interface HeaderProps {
  marketStatus: string;
  lastFetchTime: string | null;
  lastCandleTime: string | null;
  dataDelaySeconds: number | null;
  freshnessLabel: FreshnessLabel;
  timeframe: Timeframe;
  universe: Universe;
  loading: boolean;
  onTimeframeChange: (tf: Timeframe) => void;
  onUniverseChange: (u: Universe) => void;
  onRefresh: () => void;
}

const TIMEFRAMES: Timeframe[] = ["1m", "5m", "15m"];
const UNIVERSES: { value: Universe; label: string }[] = [
  { value: "NIFTY500", label: "NIFTY 500" },
  { value: "NIFTY100", label: "NIFTY 100" },
];

export function Header({
  marketStatus,
  lastFetchTime,
  lastCandleTime,
  dataDelaySeconds,
  freshnessLabel,
  timeframe,
  universe,
  loading,
  onTimeframeChange,
  onUniverseChange,
  onRefresh,
}: HeaderProps) {
  const isLiveMarket = marketStatus === "LIVE_TRADING" || marketStatus === "OPENING_RANGE";
  const freshnessClass =
    freshnessLabel === "LIVE"
      ? "border-emerald-500/40 bg-emerald-500/15 text-emerald-300"
      : freshnessLabel === "DELAYED"
      ? "border-amber-500/40 bg-amber-500/15 text-amber-300"
      : "border-slate-600/60 bg-slate-800/80 text-slate-300";

  return (
    <header className="sticky top-0 z-30 border-b border-slate-800/80 bg-[#070b12]/90 backdrop-blur-md">
      <div className="mx-auto flex max-w-[1600px] flex-col gap-3 px-4 py-3 sm:px-6 lg:flex-row lg:items-center lg:justify-between">
        {/* Brand & live market status */}
        <div className="flex flex-wrap items-center gap-3">
          <div className="flex items-center gap-2.5">
            <div className="flex h-9 w-9 items-center justify-center rounded-lg border border-emerald-500/30 bg-emerald-500/10 text-emerald-400">
              <Activity className="h-4.5 w-4.5" />
            </div>
            <div>
              <h1 className="text-sm font-bold tracking-wider text-white sm:text-base">
                ORB + FVG RETEST SCREENER
              </h1>
              <p className="text-[11px] text-slate-400">
                NSE · Moneycontrol Volume Shockers · Pine Script v6 Engine
              </p>
            </div>
          </div>

          <div className="flex flex-wrap items-center gap-2">
            <span
              className={`inline-flex items-center gap-1.5 rounded-full border px-2.5 py-1 text-[11px] font-medium ${
                isLiveMarket
                  ? "border-emerald-500/35 bg-emerald-500/10 text-emerald-300"
                  : "border-slate-700 bg-slate-800/80 text-slate-300"
              }`}
            >
              <span
                className={`h-1.5 w-1.5 rounded-full ${
                  isLiveMarket ? "animate-pulse bg-emerald-400" : "bg-slate-400"
                }`}
              />
              {formatMarketStatus(marketStatus)}
            </span>

            <span
              className={`inline-flex items-center gap-1 rounded-full border px-2.5 py-1 font-mono text-[11px] font-bold tracking-wide ${freshnessClass}`}
              title="Honest freshness label based on completed candle close timestamp"
            >
              {freshnessLabel}
              {dataDelaySeconds !== null && (
                <span className="font-normal opacity-90">
                  · {formatDelaySeconds(dataDelaySeconds)}
                </span>
              )}
            </span>

            <span
              className="inline-flex items-center gap-1 rounded-full border border-slate-800 bg-slate-900/90 px-2.5 py-1 font-mono text-[11px] text-slate-400"
              title="Last successful market data fetch time (IST)"
            >
              <Clock className="h-3 w-3 text-slate-500" />
              Fetch: {lastFetchTime ? formatISTTime(lastFetchTime, true) : "—"}
            </span>

            <span
              className="inline-flex items-center gap-1 rounded-full border border-slate-800 bg-slate-900/90 px-2.5 py-1 font-mono text-[11px] text-slate-400"
              title="Last completed candle close timestamp (IST)"
            >
              Candle: {lastCandleTime ? formatISTTime(lastCandleTime, true) : "—"}
            </span>
          </div>
        </div>

        {/* Controls */}
        <div className="flex flex-wrap items-center gap-2">
          {/* Timeframe Selector */}
          <div
            className="inline-flex rounded-lg border border-slate-800 bg-[#0d1420] p-0.5"
            role="group"
            aria-label="Candle timeframe"
          >
            {TIMEFRAMES.map((tf) => (
              <button
                key={tf}
                type="button"
                onClick={() => onTimeframeChange(tf)}
                className={`rounded-md px-2.5 py-1 font-mono text-xs font-medium transition ${
                  timeframe === tf
                    ? "bg-slate-700/90 text-white shadow-sm"
                    : "text-slate-400 hover:text-slate-200"
                }`}
              >
                {tf}
              </button>
            ))}
          </div>

          {/* Universe Selector */}
          <div
            className="inline-flex rounded-lg border border-slate-800 bg-[#0d1420] p-0.5"
            role="group"
            aria-label="Index universe"
          >
            {UNIVERSES.map((u) => (
              <button
                key={u.value}
                type="button"
                onClick={() => onUniverseChange(u.value)}
                className={`rounded-md px-2.5 py-1 text-xs font-medium transition ${
                  universe === u.value
                    ? "bg-emerald-600/25 text-emerald-300 ring-1 ring-emerald-500/40"
                    : "text-slate-400 hover:text-slate-200"
                }`}
              >
                {u.label}
              </button>
            ))}
          </div>

          {/* Refresh Button */}
          <button
            type="button"
            onClick={onRefresh}
            disabled={loading}
            className="inline-flex items-center gap-1.5 rounded-lg border border-slate-700 bg-[#121c2c] px-3 py-1.5 text-xs font-medium text-slate-100 transition hover:border-slate-500 hover:bg-slate-800 disabled:cursor-not-allowed disabled:opacity-60"
          >
            <RefreshCw className={`h-3.5 w-3.5 ${loading ? "animate-spin text-emerald-400" : ""}`} />
            <span>{loading ? "Refreshing..." : "Refresh"}</span>
          </button>
        </div>
      </div>
    </header>
  );
}
