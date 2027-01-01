"use client";

import type { MomentumCounts } from "@/lib/momentum";

interface MomentumSummaryStripProps {
  counts: MomentumCounts;
  activeStage: string;
  onStageChange: (stage: string) => void;
}

export function MomentumSummaryStrip({
  counts,
  activeStage,
  onStageChange,
}: MomentumSummaryStripProps) {
  const cards = [
    {
      key: "FRESH_EXPANSION",
      label: "Fresh Expansion",
      value: counts.fresh_expansion,
      accent: "text-cyan-400",
      ring: "border-cyan-500/50 bg-cyan-500/10",
    },
    {
      key: "BULLISH_EXPANSION",
      label: "Bullish Expansion",
      value: counts.bullish_expansion,
      accent: "text-emerald-400",
      ring: "border-emerald-500/50 bg-emerald-500/10",
    },
    {
      key: "BEARISH_EXPANSION",
      label: "Bearish Expansion",
      value: counts.bearish_expansion,
      accent: "text-rose-400",
      ring: "border-rose-500/50 bg-rose-500/10",
    },
    {
      key: "EXPANSION_CONTINUATION",
      label: "Continuation",
      value: counts.continuation,
      accent: "text-sky-400",
      ring: "border-sky-500/50 bg-sky-500/10",
    },
    {
      key: "FVG_PULLBACK",
      label: "Pullback Opps",
      value: counts.pullback,
      accent: "text-amber-400",
      ring: "border-amber-500/50 bg-amber-500/10",
    },
  ];

  return (
    <div className="space-y-2">
      <div className="grid grid-cols-2 gap-2.5 sm:grid-cols-3 lg:grid-cols-5">
        {cards.map((card) => {
          const selected = activeStage === card.key;
          return (
            <button
              key={card.key}
              type="button"
              onClick={() => onStageChange(selected ? "ALL" : card.key)}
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
                  selected
                    ? "scale-125 bg-current " + card.accent
                    : "bg-slate-700 group-hover:bg-slate-500"
                }`}
              />
            </button>
          );
        })}
      </div>

      {activeStage !== "ALL" && (
        <div className="flex items-center justify-between rounded-lg border border-slate-800 bg-[#0a1019] px-3 py-1.5 text-[11px] text-slate-400">
          <span>
            Filtered stage: <strong className="font-mono text-slate-200">{activeStage.replace(/_/g, " ")}</strong>
          </span>
          <button
            type="button"
            onClick={() => onStageChange("ALL")}
            className="font-medium text-emerald-400 hover:text-emerald-300"
          >
            Show All ({counts.total})
          </button>
        </div>
      )}
    </div>
  );
}
