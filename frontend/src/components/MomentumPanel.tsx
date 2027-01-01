"use client";

import { useEffect, useState } from "react";
import { AlertTriangle, Info, X } from "lucide-react";
import { formatDelaySeconds, formatINR, formatISTTime, formatPct, formatRvol } from "@/lib/format";
import {
  getMomentumChart,
  toSharedChartData,
  type MomentumChartResponse,
  type MomentumRow,
} from "@/lib/momentum";
import type { Timeframe } from "@/lib/types";
import { CandlestickChart } from "./CandlestickChart";
import { StageBadge } from "./MomentumTable";

interface MomentumPanelProps {
  row: MomentumRow;
  timeframe: Timeframe;
  onClose?: () => void;
}

export function MomentumPanel({ row, timeframe, onClose }: MomentumPanelProps) {
  const [chart, setChart] = useState<MomentumChartResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [err, setErr] = useState<string | null>(null);

  useEffect(() => {
    let active = true;
    setLoading(true);
    setErr(null);
    getMomentumChart(row.symbol, timeframe)
      .then((res) => {
        if (active) setChart(res);
      })
      .catch((e: Error) => {
        if (active) setErr(e.message);
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => {
      active = false;
    };
  }, [row.symbol, timeframe]);

  const metrics = [
    { label: "Breakout Time", value: formatISTTime(row.breakout_time, true) },
    { label: "Expansion Time", value: formatISTTime(row.expansion_time, true) },
    { label: "ORB High / Low", value: `${formatINR(row.orb_high)} / ${formatINR(row.orb_low)}` },
    { label: "ATR(14)", value: formatINR(row.atr) },
    { label: "Expansion RVOL", value: formatRvol(row.expansion_rvol ?? row.rvol) },
    {
      label: "Body / ATR Ratio",
      value:
        (row.expansion_body_atr ?? row.atr_expansion_ratio) !== null
          ? `${(row.expansion_body_atr ?? row.atr_expansion_ratio)?.toFixed(2)}×`
          : "—",
    },
    { label: "Session VWAP", value: `${formatINR(row.vwap)} (${row.vwap_status})` },
    {
      label: "Close Location",
      value: row.close_location !== null ? `${Math.round(row.close_location * 100)}%` : "—",
    },
  ];

  return (
    <aside className="rounded-xl border border-slate-800/80 bg-[#0d1420] p-4">
      <div className="flex items-start justify-between gap-3 border-b border-slate-800/80 pb-3">
        <div className="min-w-0">
          <div className="flex flex-wrap items-center gap-2">
            <h2 className="font-mono text-lg font-bold text-white">{row.symbol}</h2>
            <StageBadge
              stage={row.expansion_stage}
              isActionableLive={row.is_actionable_live}
              freshnessLabel={row.freshness_label}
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
              {row.freshness_label} · {formatDelaySeconds(row.data_delay_seconds)}
            </span>
          </div>
        </div>

        {onClose && (
          <button
            type="button"
            onClick={onClose}
            aria-label="Close momentum detail panel"
            className="rounded-lg border border-slate-800 p-1 text-slate-400 transition hover:border-slate-600 hover:text-white"
          >
            <X className="h-4 w-4" />
          </button>
        )}
      </div>

      {(chart?.warning || row.freshness_label !== "LIVE") && (
        <div className="mt-3 flex items-start gap-2 rounded-lg border border-amber-500/30 bg-amber-500/10 px-3 py-2 text-[11px] text-amber-200">
          <AlertTriangle className="mt-0.5 h-3.5 w-3.5 shrink-0 text-amber-400" />
          <span>
            {chart?.warning ||
              `Data is ${row.freshness_label}. Historical or delayed expansion classifications are NOT actionable live entries.`}
          </span>
        </div>
      )}

      <div className="mt-3">
        {loading ? (
          <div className="flex h-[320px] items-center justify-center rounded-lg border border-slate-800 bg-[#090f1a] text-xs text-slate-400">
            Loading {row.symbol} momentum chart...
          </div>
        ) : err ? (
          <div className="flex h-[320px] items-center justify-center rounded-lg border border-rose-500/20 bg-rose-500/5 px-4 text-center text-xs text-rose-300">
            {err}
          </div>
        ) : chart ? (
          <CandlestickChart data={toSharedChartData(chart)} height={340} />
        ) : null}
      </div>

      <div className="mt-2 flex flex-wrap gap-3 text-[10px] text-slate-400">
        <span><strong className="text-sky-400">BRK↑/↓</strong> Breakout candle</span>
        <span><strong className="text-emerald-400">EXP↑/↓</strong> Expansion candle</span>
        <span><strong className="text-amber-400">PB</strong> Pullback / Retest</span>
        <span><strong className="text-slate-400">FAIL</strong> Returned inside ORB</span>
      </div>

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

      <p className="mt-3 flex items-start gap-1.5 text-[10px] leading-relaxed text-slate-400">
        <Info className="mt-0.5 h-3 w-3 shrink-0 text-slate-500" />
        <span>
          ORB Momentum Expansion evaluates completed candles only using ATR(14), RVOL vs previous
          20 completed bars, upper/lower 25% close location, and VWAP alignment. Informational only — no order execution.
        </span>
      </p>
    </aside>
  );
}
