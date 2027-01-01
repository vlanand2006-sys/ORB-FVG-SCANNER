"use client";

import type { ScannerCounts } from "@/lib/types";

interface SummaryStripProps {
  counts: ScannerCounts;
  activeFilter: string;
  onFilterChange: (signal: string) => void;
}

export function SummaryStrip({ counts, activeFilter, onFilterChange }: SummaryStripProps) {
  const cards = [
    {
      key: "ALL",
      label: "Watchlist",
      value: counts.total,
      accent: "text-slate-100",
      ring: "border-slate-600/80 bg-slate-800/50",
    },
    {
      key: "BUY",
      label: "Live BUY",
      value: counts.buy,
      accent: "text-emerald-400",
      ring: "border-emerald-500/50 bg-emerald-500/10",
    },
    {
      key: "SELL",
      label: "Live SELL",
      value: counts.sell,
      accent: "text-rose-400",
      ring: "border-rose-500/50 bg-rose-500/10",
    },
    {
      key: "WAITING",
      label: "WAITING",
      value: counts.waiting,
      accent: "text-amber-400",
      ring: "border-amber-500/50 bg-amber-500/10",
    },
    {
      key: "CLOSED",
      label: "EXPIRED / REJECTED",
      value: counts.expired + counts.rejected,
      accent: "text-slate-400",
      ring: "border-slate-500/50 bg-slate-700/30",
    },
  ];

  if (counts.historical_signals > 0) {
    cards.push({
      key: "HISTORICAL",
      label: "Hist. / Stale Signals",
      value: counts.historical_signals,
      accent: "text-slate-300",
      ring: "border-slate-500/50 bg-slate-700/35",
    });
  }

  return (
    <div
      className={`grid grid-cols-2 gap-2.5 sm:grid-cols-3 ${
        cards.length > 5 ? "lg:grid-cols-6" : "lg:grid-cols-5"
      }`}
    >
      {cards.map((card) => {
        const selected = activeFilter === card.key;
        return (
          <button
            key={card.key}
            type="button"
            onClick={() => onFilterChange(card.key)}
            className={`group flex items-center justify-between rounded-xl border px-3.5 py-2.5 text-left transition ${
              selected
                ? card.ring
                : "border-slate-800/80 bg-[#0d1420] hover:border-slate-700 hover:bg-[#111a29]"
            }`}
          >
            <div>
              <p className="text-[11px] font-medium uppercase tracking-wider text-slate-400">
                {card.label}
              </p>
              <p className={`mt-0.5 font-mono text-xl font-bold tabular-nums ${card.accent}`}>
                {card.value}
              </p>
            </div>
            <span
              className={`h-2 w-2 rounded-full transition ${
                selected ? "scale-125 bg-current " + card.accent : "bg-slate-700 group-hover:bg-slate-500"
              }`}
            />
          </button>
        );
      })}
    </div>
  );
}
