"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import { AlertTriangle, ExternalLink, Info, X } from "lucide-react";
import { getChartData } from "@/lib/api";
import { formatINR, formatISTTime, formatPct, formatReason, formatRvol } from "@/lib/format";
import type { ChartResponse, ScannerRow, Timeframe } from "@/lib/types";
import { CandlestickChart } from "./CandlestickChart";
import { SignalBadge } from "./ScreenerTable";

interface StockDetailPanelProps {
  row: ScannerRow;
  timeframe: Timeframe;
  onClose?: () => void;
}

export function StockDetailPanel({ row, timeframe, onClose }: StockDetailPanelProps) {
  const [chart, setChart] = useState<ChartResponse | null>(null);
  const [loadingChart, setLoadingChart] = useState(true);
  const [chartErr, setChartErr] = useState<string | null>(null);

  useEffect(() => {
    let active = true;
    setLoadingChart(true);
    setChartErr(null);
    getChartData(row.symbol, timeframe)
      .then((res) => {
        if (active) setChart(res);
      })
      .catch((err: Error) => {
        if (active) setChartErr(err.message);
      })
      .finally(() => {
        if (active) setLoadingChart(false);
      });
    return () => {
      active = false;
    };
  }, [row.symbol, timeframe]);

  const metrics = [
    { label: "Breakout Time", value: formatISTTime(row.breakout_time, true) },
    { label: "FVG Confirm", value: formatISTTime(row.fvg_confirm_time, true) },
    { label: "Retest Time", value: formatISTTime(row.retest_time, true) },
    {
      label: "FVG Boundaries",
      value:
        row.fvg_top !== null && row.fvg_bottom !== null
          ? `${formatINR(row.fvg_bottom)} – ${formatINR(row.fvg_top)}`
          : "—",
    },
    { label: "ORB High", value: formatINR(row.orb_high) },
    { label: "ORB Low", value: formatINR(row.orb_low) },
    { label: "RVOL (vs SMA20[2])", value: formatRvol(row.rvol) },
    { label: "Session VWAP", value: formatINR(row.vwap) },
  ];

  return (
    <aside className="rounded-xl border border-slate-800/80 bg-[#0d1420] p-4">
      {/* Header */}
      <div className="flex items-start justify-between gap-3 border-b border-slate-800/80 pb-3">
        <div className="min-w-0">
          <div className="flex flex-wrap items-center gap-2">
            <h2 className="font-mono text-lg font-bold text-white">{row.symbol}</h2>
            <SignalBadge
              signal={row.signal}
              isActionableLive={row.is_actionable_live}
              signalMode={row.signal_mode}
            />
            <span className="rounded bg-slate-800 px-1.5 py-0.5 font-mono text-[10px] text-slate-300">
              {timeframe}
            </span>
          </div>
          <p className="mt-0.5 truncate text-xs text-slate-400">{row.company_name}</p>
          <div className="mt-1.5 flex items-baseline gap-2.5 font-mono tabular-nums">
            <span className="text-base font-semibold text-slate-100">{formatINR(row.price)}</span>
            <span
              className={`text-xs font-medium ${
                (row.pct_change ?? 0) >= 0 ? "text-emerald-400" : "text-rose-400"
              }`}
            >
              {formatPct(row.pct_change)}
            </span>
            <span className="text-[11px] text-slate-500">
              {formatReason(row.status_reason)}
            </span>
          </div>
        </div>

        <div className="flex items-center gap-1.5">
          <Link
            href={`/stock/${encodeURIComponent(row.symbol)}?timeframe=${timeframe}`}
            className="inline-flex items-center gap-1 rounded-lg border border-slate-700 bg-slate-900 px-2.5 py-1 text-[11px] font-medium text-slate-200 transition hover:border-emerald-500/40 hover:text-emerald-300"
          >
            <ExternalLink className="h-3 w-3" />
            Full Chart
          </Link>
          {onClose && (
            <button
              type="button"
              onClick={onClose}
              aria-label="Close detail panel"
              className="rounded-lg border border-slate-800 p-1 text-slate-400 transition hover:border-slate-600 hover:text-white"
            >
              <X className="h-4 w-4" />
            </button>
          )}
        </div>
      </div>

      {/* Stale warning if any */}
      {(row.data_stale || chart?.warning) && (
        <div className="mt-3 flex items-start gap-2 rounded-lg border border-amber-500/30 bg-amber-500/10 px-3 py-2 text-[11px] text-amber-200">
          <AlertTriangle className="mt-0.5 h-3.5 w-3.5 shrink-0 text-amber-400" />
          <span>{chart?.warning || row.data_error || "Data may be stale (Yahoo Finance is not guaranteed real-time)."}</span>
        </div>
      )}

      {/* Embedded Chart */}
      <div className="mt-3">
        {loadingChart ? (
          <div className="flex h-[320px] items-center justify-center rounded-lg border border-slate-800 bg-[#090f1a] text-xs text-slate-400">
            Loading {row.symbol} {timeframe} session chart...
          </div>
        ) : chartErr ? (
          <div className="flex h-[320px] items-center justify-center rounded-lg border border-rose-500/20 bg-rose-500/5 px-4 text-center text-xs text-rose-300">
            {chartErr}
          </div>
        ) : chart ? (
          <CandlestickChart data={chart} height={320} />
        ) : null}
      </div>

      {/* Strategy Telemetry Grid */}
      <div className="mt-3 grid grid-cols-2 gap-2">
        {metrics.map((m) => (
          <div key={m.label} className="rounded-lg border border-slate-800/70 bg-[#090f1a] px-2.5 py-2">
            <p className="text-[10px] uppercase tracking-wider text-slate-500">{m.label}</p>
            <p className="mt-0.5 font-mono text-xs font-medium tabular-nums text-slate-100">
              {m.value}
            </p>
          </div>
        ))}
      </div>

      {/* Informational Risk Reference */}
      <div className="mt-3 rounded-lg border border-slate-700/80 bg-[#0a1220] p-3">
        <div className="flex items-center justify-between">
          <span className="text-[11px] font-semibold uppercase tracking-wider text-slate-300">
            {row.is_actionable_live
              ? "Reference Risk Plan (Live)"
              : "Historical / Non-Actionable Reference"}
          </span>
          <span className="text-[10px] text-slate-500">₹1,00,000 · 0.5% risk · 2:1 R:R</span>
        </div>

        <div className="mt-2 grid grid-cols-2 gap-2 sm:grid-cols-4">
          <div>
            <p className="text-[10px] text-slate-500">Ref Price</p>
            <p className="font-mono text-xs font-semibold tabular-nums text-white">
              {formatINR(row.reference_price)}
            </p>
          </div>
          <div>
            <p className="text-[10px] text-slate-500">Stop Loss</p>
            <p className="font-mono text-xs font-semibold tabular-nums text-rose-400">
              {formatINR(row.stop_loss)}
            </p>
          </div>
          <div>
            <p className="text-[10px] text-slate-500">Target (2:1)</p>
            <p className="font-mono text-xs font-semibold tabular-nums text-emerald-400">
              {formatINR(row.target)}
            </p>
          </div>
          <div>
            <p className="text-[10px] text-slate-500">Ref Qty</p>
            <p className="font-mono text-xs font-semibold tabular-nums text-sky-300">
              {row.ref_quantity ?? "—"}
            </p>
          </div>
        </div>

        <p className="mt-2.5 flex items-start gap-1.5 text-[10px] leading-relaxed text-slate-400">
          <Info className="mt-0.5 h-3 w-3 shrink-0 text-slate-500" />
          <span>
            Signal reference price is the completed retest candle close — NOT an executable fill.
            No brokerage integration or order execution is performed.
          </span>
        </p>
      </div>
    </aside>
  );
}
