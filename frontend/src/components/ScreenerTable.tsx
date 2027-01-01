"use client";

import Link from "next/link";
import { ArrowUpRight, Search } from "lucide-react";
import { formatINR, formatPct, formatReason, formatRvol } from "@/lib/format";
import type { ScannerRow, SortMode, Timeframe } from "@/lib/types";

interface ScreenerTableProps {
  rows: ScannerRow[];
  selectedSymbol: string | null;
  sort: SortMode;
  search: string;
  timeframe: Timeframe;
  onSortChange: (sort: SortMode) => void;
  onSearchChange: (q: string) => void;
  onSelect: (row: ScannerRow) => void;
}

const SORT_OPTIONS: { value: SortMode; label: string }[] = [
  { value: "rank", label: "Moneycontrol Rank" },
  { value: "fvg_priority", label: "FVG Priority" },
  { value: "completion", label: "Strategy Completion" },
  { value: "rvol", label: "Highest RVOL" },
  { value: "pct_change", label: "Strongest % Move" },
];

export function SignalBadge({
  signal,
  isActionableLive = false,
  signalMode = "HISTORICAL",
}: {
  signal: string;
  isActionableLive?: boolean;
  signalMode?: string;
}) {
  const s = signal.toUpperCase();
  if ((s === "BUY" || s === "SELL") && !isActionableLive) {
    const prefix = signalMode === "STALE" ? "STALE" : "HIST";
    return (
      <span
        title="Historical or stale session signal — NOT an actionable live signal"
        className="inline-flex min-w-[84px] items-center justify-center rounded-md border border-slate-500/45 bg-slate-700/45 px-2 py-0.5 font-mono text-[10px] font-semibold tracking-wide text-slate-300"
      >
        {prefix} {s}
      </span>
    );
  }
  if (s === "BUY") {
    return (
      <span className="inline-flex min-w-[78px] items-center justify-center rounded-md border border-emerald-500/40 bg-emerald-500/15 px-2 py-0.5 font-mono text-[11px] font-bold tracking-wide text-emerald-300">
        BUY
      </span>
    );
  }
  if (s === "SELL") {
    return (
      <span className="inline-flex min-w-[78px] items-center justify-center rounded-md border border-rose-500/40 bg-rose-500/15 px-2 py-0.5 font-mono text-[11px] font-bold tracking-wide text-rose-300">
        SELL
      </span>
    );
  }
  if (s === "WAITING") {
    return (
      <span className="inline-flex min-w-[78px] items-center justify-center rounded-md border border-amber-500/40 bg-amber-500/15 px-2 py-0.5 font-mono text-[11px] font-semibold tracking-wide text-amber-300">
        WAITING
      </span>
    );
  }
  return (
    <span className="inline-flex min-w-[78px] items-center justify-center rounded-md border border-slate-600/50 bg-slate-700/35 px-2 py-0.5 font-mono text-[11px] font-semibold tracking-wide text-slate-300">
      {s}
    </span>
  );
}

function StageChip({ value }: { value: string }) {
  const v = value.toUpperCase();
  if (v === "BULLISH" || v === "CONFIRMED") {
    return <span className="text-xs font-medium text-emerald-400">{v}</span>;
  }
  if (v === "BEARISH") {
    return <span className="text-xs font-medium text-rose-400">{v}</span>;
  }
  if (v === "WAITING") {
    return <span className="text-xs font-medium text-amber-400">WAITING</span>;
  }
  if (v === "FAILED" || v === "EXPIRED") {
    return <span className="text-xs font-medium text-slate-400">{v}</span>;
  }
  return <span className="text-xs text-slate-500">—</span>;
}

export function ScreenerTable({
  rows,
  selectedSymbol,
  sort,
  search,
  timeframe,
  onSortChange,
  onSearchChange,
  onSelect,
}: ScreenerTableProps) {
  return (
    <section className="overflow-hidden rounded-xl border border-slate-800/80 bg-[#0d1420]">
      {/* Table toolbar */}
      <div className="flex flex-col gap-2.5 border-b border-slate-800/80 px-4 py-3 sm:flex-row sm:items-center sm:justify-between">
        <div className="relative flex-1 sm:max-w-xs">
          <Search className="pointer-events-none absolute left-2.5 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-slate-500" />
          <input
            type="text"
            value={search}
            onChange={(e) => onSearchChange(e.target.value)}
            placeholder="Filter symbol or company..."
            className="w-full rounded-lg border border-slate-700/80 bg-[#070b12] py-1.5 pl-8 pr-3 text-xs text-slate-100 placeholder:text-slate-500 focus:border-emerald-500/50 focus:outline-none"
          />
        </div>

        <div className="flex items-center gap-2">
          <label htmlFor="sort-select" className="text-[11px] font-medium uppercase tracking-wider text-slate-400">
            Sort
          </label>
          <select
            id="sort-select"
            value={sort}
            onChange={(e) => onSortChange(e.target.value as SortMode)}
            className="rounded-lg border border-slate-700/80 bg-[#070b12] px-2.5 py-1.5 text-xs text-slate-100 focus:border-emerald-500/50 focus:outline-none"
          >
            {SORT_OPTIONS.map((opt) => (
              <option key={opt.value} value={opt.value}>
                {opt.label}
              </option>
            ))}
          </select>
        </div>
      </div>

      {/* Responsive table */}
      <div className="overflow-x-auto">
        <table className="w-full min-w-[820px] border-collapse text-left text-xs">
          <thead>
            <tr className="border-b border-slate-800/90 bg-[#0a1019] text-[11px] uppercase tracking-wider text-slate-400">
              <th className="px-3.5 py-2.5 text-right font-semibold">Rank</th>
              <th className="px-3.5 py-2.5 font-semibold">Symbol</th>
              <th className="px-3.5 py-2.5 text-right font-semibold">Price</th>
              <th className="px-3.5 py-2.5 text-right font-semibold">% Change</th>
              <th className="px-3.5 py-2.5 font-semibold">ORB Breakout</th>
              <th className="px-3.5 py-2.5 font-semibold">FVG</th>
              <th className="px-3.5 py-2.5 font-semibold">Retest</th>
              <th className="px-3.5 py-2.5 font-semibold">Volume Confirm</th>
              <th className="px-3.5 py-2.5 text-center font-semibold">Signal</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-slate-800/60">
            {rows.length === 0 ? (
              <tr>
                <td colSpan={9} className="px-4 py-10 text-center text-sm text-slate-400">
                  No stocks match the current filter. Developing setups are never hidden — try resetting filters or refreshing data.
                </td>
              </tr>
            ) : (
              rows.map((row) => {
                const isSelected = selectedSymbol === row.symbol;
                const pct = row.pct_change;
                const pctClass =
                  pct === null
                    ? "text-slate-400"
                    : pct > 0
                    ? "text-emerald-400"
                    : pct < 0
                    ? "text-rose-400"
                    : "text-slate-300";

                return (
                  <tr
                    key={row.symbol}
                    onClick={() => onSelect(row)}
                    className={`cursor-pointer transition ${
                      isSelected
                        ? "bg-emerald-500/10"
                        : "hover:bg-slate-800/45"
                    }`}
                  >
                    <td className="px-3.5 py-2.5 text-right font-mono tabular-nums text-slate-400">
                      {row.mc_rank ?? "—"}
                    </td>
                    <td className="px-3.5 py-2.5">
                      <div className="flex items-center gap-2">
                        <div>
                          <div className="flex items-center gap-1.5">
                            <span className="font-mono text-[13px] font-semibold text-white">
                              {row.symbol}
                            </span>
                            {row.in_nifty100 && (
                              <span className="rounded bg-sky-500/15 px-1.5 py-0.5 text-[9px] font-semibold text-sky-300">
                                N100
                              </span>
                            )}
                            {!row.in_current_source && (
                              <span
                                title="Retained in cumulative intraday watchlist"
                                className="rounded bg-slate-700/60 px-1.5 py-0.5 text-[9px] font-medium text-slate-300"
                              >
                                WL
                              </span>
                            )}
                            <Link
                              href={`/stock/${encodeURIComponent(row.symbol)}?timeframe=${timeframe}`}
                              onClick={(e) => e.stopPropagation()}
                              title="Open full chart view"
                              className="text-slate-500 transition hover:text-emerald-300"
                            >
                              <ArrowUpRight className="h-3.5 w-3.5" />
                            </Link>
                          </div>
                          <p className="max-w-[190px] truncate text-[11px] text-slate-400">
                            {row.company_name}
                          </p>
                        </div>
                      </div>
                    </td>
                    <td className="px-3.5 py-2.5 text-right font-mono tabular-nums text-slate-100">
                      {formatINR(row.price)}
                    </td>
                    <td className={`px-3.5 py-2.5 text-right font-mono font-medium tabular-nums ${pctClass}`}>
                      {formatPct(pct)}
                    </td>
                    <td className="px-3.5 py-2.5">
                      <StageChip value={row.orb_breakout} />
                    </td>
                    <td className="px-3.5 py-2.5">
                      <StageChip value={row.fvg_state} />
                    </td>
                    <td className="px-3.5 py-2.5">
                      <StageChip value={row.retest_state} />
                    </td>
                    <td className="px-3.5 py-2.5">
                      <div className="flex items-center gap-1.5">
                        <StageChip value={row.volume_confirm} />
                        {row.rvol !== null && (
                          <span className="font-mono text-[11px] tabular-nums text-slate-400">
                            ({formatRvol(row.rvol)})
                          </span>
                        )}
                      </div>
                    </td>
                    <td className="px-3.5 py-2.5 text-center" title={formatReason(row.status_reason)}>
                      <SignalBadge
                        signal={row.signal}
                        isActionableLive={row.is_actionable_live}
                        signalMode={row.signal_mode}
                      />
                    </td>
                  </tr>
                );
              })
            )}
          </tbody>
        </table>
      </div>
    </section>
  );
}
