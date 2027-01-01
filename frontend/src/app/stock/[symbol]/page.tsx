"use client";

import { Suspense, use, useEffect, useState } from "react";
import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { AlertTriangle, ArrowLeft, Info } from "lucide-react";
import { getChartData, getStockDetail } from "@/lib/api";
import { formatINR, formatISTTime, formatReason, formatRvol } from "@/lib/format";
import type { ChartResponse, StockDetailResponse, Timeframe } from "@/lib/types";
import { CandlestickChart } from "@/components/CandlestickChart";
import { SignalBadge } from "@/components/ScreenerTable";

const TIMEFRAMES: Timeframe[] = ["1m", "5m", "15m"];

function StockChartContent({ symbol }: { symbol: string }) {
  const searchParams = useSearchParams();
  const initialTf = (searchParams.get("timeframe") as Timeframe) || "5m";
  const [timeframe, setTimeframe] = useState<Timeframe>(
    TIMEFRAMES.includes(initialTf) ? initialTf : "5m"
  );
  const [chart, setChart] = useState<ChartResponse | null>(null);
  const [detail, setDetail] = useState<StockDetailResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let active = true;
    setLoading(true);
    setError(null);
    Promise.all([
      getChartData(symbol, timeframe),
      getStockDetail(symbol, timeframe).catch(() => null),
    ])
      .then(([c, d]) => {
        if (!active) return;
        setChart(c);
        setDetail(d);
      })
      .catch((err: Error) => {
        if (active) setError(err.message);
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => {
      active = false;
    };
  }, [symbol, timeframe]);

  const row = detail?.row;

  return (
    <div className="min-h-screen bg-[#070b12]">
      <header className="sticky top-0 z-20 border-b border-slate-800/80 bg-[#070b12]/95 backdrop-blur-md">
        <div className="mx-auto flex max-w-[1400px] flex-wrap items-center justify-between gap-3 px-4 py-3 sm:px-6">
          <div className="flex items-center gap-3">
            <Link
              href="/"
              className="inline-flex items-center gap-1 rounded-lg border border-slate-700 bg-slate-900 px-2.5 py-1.5 text-xs text-slate-200 transition hover:border-slate-500"
            >
              <ArrowLeft className="h-3.5 w-3.5" />
              Screener
            </Link>
            <div>
              <div className="flex items-center gap-2">
                <h1 className="font-mono text-lg font-bold text-white">{symbol}</h1>
                {chart && (
                  <SignalBadge
                    signal={chart.signal}
                    isActionableLive={chart.is_actionable_live}
                    signalMode={chart.signal_mode}
                  />
                )}
              </div>
              <p className="text-[11px] text-slate-400">
                {chart?.company_name || row?.company_name || symbol} · {chart?.yahoo_symbol || `${symbol}.NS`}
              </p>
            </div>
          </div>

          <div className="inline-flex rounded-lg border border-slate-800 bg-[#0d1420] p-0.5">
            {TIMEFRAMES.map((tf) => (
              <button
                key={tf}
                type="button"
                onClick={() => setTimeframe(tf)}
                className={`rounded-md px-3 py-1 font-mono text-xs font-medium transition ${
                  timeframe === tf ? "bg-slate-700 text-white" : "text-slate-400 hover:text-slate-200"
                }`}
              >
                {tf}
              </button>
            ))}
          </div>
        </div>
      </header>

      <main className="mx-auto max-w-[1400px] space-y-4 px-4 py-4 sm:px-6">
        {chart?.warning && (
          <div className="flex items-start gap-2 rounded-xl border border-amber-500/30 bg-amber-500/10 px-4 py-2.5 text-xs text-amber-200">
            <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-amber-400" />
            <span>{chart.warning}</span>
          </div>
        )}

        {error && (
          <div className="rounded-xl border border-rose-500/30 bg-rose-500/10 px-4 py-3 text-xs text-rose-200">
            {error}
          </div>
        )}

        {loading ? (
          <div className="flex h-[480px] items-center justify-center rounded-xl border border-slate-800 bg-[#090f1a] text-sm text-slate-400">
            Loading {symbol} chart...
          </div>
        ) : chart ? (
          <CandlestickChart data={chart} height={480} />
        ) : null}

        {chart && (
          <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
            <div className="rounded-xl border border-slate-800 bg-[#0d1420] p-3.5">
              <p className="text-[11px] uppercase tracking-wider text-slate-400">Opening Range</p>
              <p className="mt-1 font-mono text-sm font-semibold tabular-nums text-emerald-400">
                H: {formatINR(chart.orb_high)}
              </p>
              <p className="font-mono text-sm font-semibold tabular-nums text-rose-400">
                L: {formatINR(chart.orb_low)}
              </p>
            </div>
            <div className="rounded-xl border border-slate-800 bg-[#0d1420] p-3.5">
              <p className="text-[11px] uppercase tracking-wider text-slate-400">VWAP & RVOL</p>
              <p className="mt-1 font-mono text-sm font-semibold tabular-nums text-amber-300">
                {formatINR(chart.vwap)}
              </p>
              <p className="font-mono text-xs text-slate-300">RVOL: {formatRvol(chart.rvol)}</p>
            </div>
            <div className="rounded-xl border border-slate-800 bg-[#0d1420] p-3.5">
              <p className="text-[11px] uppercase tracking-wider text-slate-400">Reference Plan</p>
              <p className="mt-1 font-mono text-xs text-slate-200">
                Entry: {formatINR(chart.reference_price)} · Qty: {chart.ref_quantity ?? "—"}
              </p>
              <p className="mt-0.5 font-mono text-xs text-rose-400">
                SL: {formatINR(chart.stop_loss)} ·{" "}
                <span className="text-emerald-400">TP: {formatINR(chart.target)}</span>
              </p>
            </div>
            <div className="rounded-xl border border-slate-800 bg-[#0d1420] p-3.5">
              <p className="text-[11px] uppercase tracking-wider text-slate-400">Status</p>
              <p className="mt-1 text-sm font-semibold text-white">{chart.signal}</p>
              <p className="text-xs text-slate-400">{formatReason(chart.status_reason)}</p>
            </div>
          </div>
        )}

        {detail && detail.fvg_zones.length > 0 && (
          <section className="overflow-hidden rounded-xl border border-slate-800 bg-[#0d1420]">
            <div className="border-b border-slate-800 px-4 py-2.5">
              <h2 className="text-xs font-semibold uppercase tracking-wider text-slate-300">
                Detected FVG Setups
              </h2>
            </div>
            <div className="overflow-x-auto">
              <table className="w-full min-w-[640px] text-left text-xs">
                <thead className="bg-[#0a1019] text-[10px] uppercase tracking-wider text-slate-400">
                  <tr>
                    <th className="px-4 py-2">Direction</th>
                    <th className="px-4 py-2">Breakout</th>
                    <th className="px-4 py-2">FVG Confirm</th>
                    <th className="px-4 py-2">Retest</th>
                    <th className="px-4 py-2 text-right">FVG Zone</th>
                    <th className="px-4 py-2 text-right">RVOL</th>
                    <th className="px-4 py-2">Status</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-800/60">
                  {detail.fvg_zones.map((z, idx) => (
                    <tr key={idx}>
                      <td
                        className={`px-4 py-2 font-medium ${
                          z.direction === "BULLISH" ? "text-emerald-400" : "text-rose-400"
                        }`}
                      >
                        {z.direction}
                      </td>
                      <td className="px-4 py-2 font-mono text-slate-300">
                        {formatISTTime(z.breakout_time, true)}
                      </td>
                      <td className="px-4 py-2 font-mono text-slate-300">
                        {formatISTTime(z.confirm_time, true)}
                      </td>
                      <td className="px-4 py-2 font-mono text-slate-300">
                        {formatISTTime(z.retest_time, true)}
                      </td>
                      <td className="px-4 py-2 text-right font-mono tabular-nums text-slate-200">
                        {formatINR(z.fvg_bottom)} – {formatINR(z.fvg_top)}
                      </td>
                      <td className="px-4 py-2 text-right font-mono tabular-nums text-slate-300">
                        {formatRvol(z.rvol)}
                      </td>
                      <td className="px-4 py-2 text-slate-300">{z.status}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </section>
        )}

        <p className="flex items-center justify-center gap-1.5 pb-6 text-center text-[11px] text-slate-500">
          <Info className="h-3.5 w-3.5 shrink-0" />
          Reference levels are informational only (not executable fills). Yahoo Finance intraday data is not guaranteed real-time.
        </p>
      </main>
    </div>
  );
}

export default function StockChartPage({ params }: { params: Promise<{ symbol: string }> }) {
  const resolved = use(params);
  const symbol = decodeURIComponent(resolved.symbol).toUpperCase();
  return (
    <Suspense
      fallback={
        <div className="flex min-h-screen items-center justify-center bg-[#070b12] text-sm text-slate-400">
          Loading {symbol}...
        </div>
      }
    >
      <StockChartContent symbol={symbol} />
    </Suspense>
  );
}
