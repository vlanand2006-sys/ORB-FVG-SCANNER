"use client";

import { Search } from "lucide-react";
import { formatINR, formatISTTime, formatPct, formatRvol } from "@/lib/format";
import type { MomentumRow, MomentumSort } from "@/lib/momentum";

interface MomentumTableProps {
  rows: MomentumRow[];
  selectedSymbol: string | null;
  sort: MomentumSort;
  search: string;
  loading?: boolean;
  onSortChange: (sort: MomentumSort) => void;
  onSearchChange: (q: string) => void;
  onSelect: (row: MomentumRow) => void;
}

const MOMENTUM_SORT_OPTIONS: { value: MomentumSort; label: string }[] = [
  { value: "freshest", label: "Freshest Breakout" },
  { value: "rvol", label: "Highest RVOL" },
  { value: "expansion", label: "Strongest Candle Expansion" },
  { value: "pct_change", label: "Strongest % Move" },
  { value: "pullback", label: "Pullback Opportunities" },
  { value: "nearest_orb", label: "Nearest to ORB Breakout" },
];

export function StageBadge({
  stage,
  isActionableLive,
  freshnessLabel,
}: {
  stage: string;
  isActionableLive?: boolean;
  freshnessLabel?: string;
}) {
  const s = stage.toUpperCase();
  const muted =
    !isActionableLive &&
    (s === "FRESH_EXPANSION" || s === "EXPANSION_CONTINUATION" || s === "FVG_PULLBACK");

  if (s === "FRESH_EXPANSION") {
    return (
      <span
        title={muted ? `${freshnessLabel || "STALE"} data — not an actionable live entry` : "Fresh ORB expansion"}
        className={`inline-flex items-center justify-center rounded-md border px-2 py-0.5 font-mono text-[10px] font-bold tracking-wide ${
          muted
            ? "border-slate-500/45 bg-slate-700/45 text-slate-300"
            : "border-cyan-400/45 bg-cyan-500/15 text-cyan-300"
        }`}
      >
        {muted ? `${freshnessLabel === "DELAYED" ? "DEL" : "HIST"} FRESH` : "FRESH EXP"}
      </span>
    );
  }
  if (s === "EXPANSION_CONTINUATION") {
    return (
      <span
        className={`inline-flex items-center justify-center rounded-md border px-2 py-0.5 font-mono text-[10px] font-semibold tracking-wide ${
          muted
            ? "border-slate-500/45 bg-slate-700/45 text-slate-300"
            : "border-sky-400/40 bg-sky-500/15 text-sky-300"
        }`}
      >
        CONTINUATION
      </span>
    );
  }
  if (s === "FVG_PULLBACK") {
    return (
      <span
        className={`inline-flex items-center justify-center rounded-md border px-2 py-0.5 font-mono text-[10px] font-semibold tracking-wide ${
          muted
            ? "border-slate-500/45 bg-slate-700/45 text-slate-300"
            : "border-amber-400/45 bg-amber-500/15 text-amber-300"
        }`}
      >
        FVG / PULLBACK
      </span>
    );
  }
  if (s === "EXTENDED") {
    return (
      <span className="inline-flex items-center justify-center rounded-md border border-purple-400/35 bg-purple-500/10 px-2 py-0.5 font-mono text-[10px] font-semibold tracking-wide text-purple-300">
        EXTENDED
      </span>
    );
  }
  if (s === "FAILED_EXPANSION") {
    return (
      <span className="inline-flex items-center justify-center rounded-md border border-rose-500/35 bg-rose-500/10 px-2 py-0.5 font-mono text-[10px] font-semibold tracking-wide text-rose-300">
        FAILED
      </span>
    );
  }
  return (
    <span className="inline-flex items-center justify-center rounded-md border border-slate-700/60 bg-slate-800/60 px-2 py-0.5 font-mono text-[10px] text-slate-400">
      NONE
    </span>
  );
}

export function MomentumTable({
  rows,
  selectedSymbol,
  sort,
  search,
  loading = false,
  onSortChange,
  onSearchChange,
  onSelect,
}: MomentumTableProps) {
  return (
    <section className="overflow-hidden rounded-xl border border-slate-800/80 bg-[#0d1420]">
      {/* Toolbar */}
      <div className="flex flex-col gap-2.5 border-b border-slate-800/80 px-4 py-3 sm:flex-row sm:items-center sm:justify-between">
        <div className="relative flex-1 sm:max-w-xs">
          <Search className="pointer-events-none absolute left-2.5 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-slate-500" />
          <input
            type="text"
            value={search}
            onChange={(e) => onSearchChange(e.target.value)}
            placeholder="Filter symbol or company..."
            className="w-full rounded-lg border border-slate-700/80 bg-[#070b12] py-1.5 pl-8 pr-3 text-xs text-slate-100 placeholder:text-slate-500 focus:border-cyan-500/50 focus:outline-none"
          />
        </div>

        <div className="flex items-center gap-2">
          <label
            htmlFor="momentum-sort-select"
            className="text-[11px] font-medium uppercase tracking-wider text-slate-400"
          >
            Sort
          </label>
          <select
            id="momentum-sort-select"
            value={sort}
            onChange={(e) => onSortChange(e.target.value as MomentumSort)}
            className="rounded-lg border border-slate-700/80 bg-[#070b12] px-2.5 py-1.5 text-xs text-slate-100 focus:border-cyan-500/50 focus:outline-none"
          >
            {MOMENTUM_SORT_OPTIONS.map((opt) => (
              <option key={opt.value} value={opt.value}>
                {opt.label}
              </option>
            ))}
          </select>
        </div>
      </div>

      {/* Table */}
      <div className="overflow-x-auto">
        <table className="w-full min-w-[1040px] border-collapse text-left text-xs">
          <thead>
            <tr className="border-b border-slate-800/90 bg-[#0a1019] text-[10px] uppercase tracking-wider text-slate-400">
              <th className="px-3 py-2.5 text-right font-semibold">Rank</th>
              <th className="px-3 py-2.5 font-semibold">Symbol</th>
              <th className="px-3 py-2.5 text-right font-semibold">Price</th>
              <th className="px-3 py-2.5 text-right font-semibold">% Chg</th>
              <th className="px-3 py-2.5 font-semibold">ORB Dir</th>
              <th className="px-3 py-2.5 font-semibold">Breakout Time</th>
              <th className="px-3 py-2.5 text-right font-semibold">RVOL</th>
              <th className="px-3 py-2.5 text-right font-semibold">ATR Exp</th>
              <th className="px-3 py-2.5 font-semibold">VWAP</th>
              <th className="px-3 py-2.5 font-semibold">FVG</th>
              <th className="px-3 py-2.5 text-center font-semibold">Expansion Stage</th>
              <th className="px-3 py-2.5 text-right font-semibold">Dist vs ORB</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-slate-800/60">
            {rows.length === 0 ? (
              <tr>
                <td colSpan={12} className="px-4 py-10 text-center text-sm text-slate-400">
                  {loading
                    ? "Loading completed-candle Momentum Expansion scan..."
                    : "No stocks match the selected Momentum Expansion filters."}
                </td>
              </tr>
            ) : (
              rows.map((row) => {
                const isSelected = selectedSymbol === row.symbol;
                const pctClass =
                  row.pct_change === null
                    ? "text-slate-400"
                    : row.pct_change > 0
                    ? "text-emerald-400"
                    : row.pct_change < 0
                    ? "text-rose-400"
                    : "text-slate-300";
                const dispRvol = row.expansion_rvol ?? row.rvol;
                const dispBodyAtr = row.expansion_body_atr ?? row.atr_expansion_ratio;

                return (
                  <tr
                    key={row.symbol}
                    onClick={() => onSelect(row)}
                    className={`cursor-pointer transition ${
                      isSelected ? "bg-cyan-500/10" : "hover:bg-slate-800/45"
                    }`}
                  >
                    <td className="px-3 py-2.5 text-right font-mono tabular-nums text-slate-400">
                      {row.mc_rank ?? "—"}
                    </td>
                    <td className="px-3 py-2.5">
                      <div className="flex items-center gap-1.5">
                        <span className="font-mono text-[13px] font-semibold text-white">
                          {row.symbol}
                        </span>
                        {row.in_nifty100 && (
                          <span className="rounded bg-sky-500/15 px-1 py-0.5 text-[9px] font-semibold text-sky-300">
                            N100
                          </span>
                        )}
                      </div>
                      <p className="max-w-[155px] truncate text-[10px] text-slate-400">
                        {row.company_name}
                      </p>
                    </td>
                    <td className="px-3 py-2.5 text-right font-mono tabular-nums text-slate-100">
                      {formatINR(row.price)}
                    </td>
                    <td className={`px-3 py-2.5 text-right font-mono font-medium tabular-nums ${pctClass}`}>
                      {formatPct(row.pct_change)}
                    </td>
                    <td className="px-3 py-2.5">
                      <span
                        className={`text-xs font-medium ${
                          row.orb_direction === "BULLISH"
                            ? "text-emerald-400"
                            : row.orb_direction === "BEARISH"
                            ? "text-rose-400"
                            : "text-slate-500"
                        }`}
                      >
                        {row.orb_direction}
                      </span>
                    </td>
                    <td className="px-3 py-2.5 font-mono text-[11px] text-slate-300">
                      {row.breakout_time ? formatISTTime(row.breakout_time, false) : "—"}
                    </td>
                    <td className="px-3 py-2.5 text-right font-mono tabular-nums text-slate-200">
                      {dispRvol !== null ? formatRvol(dispRvol) : "—"}
                    </td>
                    <td className="px-3 py-2.5 text-right font-mono tabular-nums text-slate-200">
                      {dispBodyAtr !== null ? `${dispBodyAtr.toFixed(2)}×` : "—"}
                    </td>
                    <td className="px-3 py-2.5">
                      <span
                        className={`text-[11px] font-medium ${
                          row.vwap_status === "ABOVE"
                            ? "text-emerald-400"
                            : row.vwap_status === "BELOW"
                            ? "text-rose-400"
                            : "text-slate-500"
                        }`}
                      >
                        {row.vwap_status}
                      </span>
                    </td>
                    <td className="px-3 py-2.5">
                      <span
                        className={`text-[11px] font-medium ${
                          row.fvg_status === "RETESTING"
                            ? "text-amber-400"
                            : row.fvg_status === "BULLISH"
                            ? "text-emerald-400"
                            : row.fvg_status === "BEARISH"
                            ? "text-rose-400"
                            : "text-slate-500"
                        }`}
                      >
                        {row.fvg_status}
                      </span>
                    </td>
                    <td className="px-3 py-2.5 text-center">
                      <StageBadge
                        stage={row.expansion_stage}
                        isActionableLive={row.is_actionable_live}
                        freshnessLabel={row.freshness_label}
                      />
                    </td>
                    <td className="px-3 py-2.5 text-right font-mono text-[11px] tabular-nums text-slate-200">
                      {row.distance_from_orb_pct !== null ? (
                        <div>
                          <span>{row.distance_from_orb_pct > 0 ? "+" : ""}{row.distance_from_orb_pct.toFixed(2)}%</span>
                          {row.distance_from_orb_atr !== null && (
                            <span className="ml-1 text-[10px] text-slate-500">
                              ({row.distance_from_orb_atr.toFixed(1)} ATR)
                            </span>
                          )}
                        </div>
                      ) : (
                        "—"
                      )}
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
