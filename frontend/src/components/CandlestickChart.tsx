"use client";

import { useEffect, useRef, useState } from "react";
import {
  ColorType,
  CrosshairMode,
  LineStyle,
  createChart,
  type IChartApi,
  type ISeriesApi,
  type SeriesMarker,
  type Time,
} from "lightweight-charts";
import type { ChartResponse } from "@/lib/types";

interface CandlestickChartProps {
  data: ChartResponse;
  height?: number;
}

interface OverlayBox {
  key: string;
  left: number;
  top: number;
  width: number;
  height: number;
  direction: string;
  status: string;
}

export function CandlestickChart({ data, height = 400 }: CandlestickChartProps) {
  const containerRef = useRef<HTMLDivElement | null>(null);
  const chartRef = useRef<IChartApi | null>(null);
  const candleSeriesRef = useRef<ISeriesApi<"Candlestick"> | null>(null);
  const [boxes, setBoxes] = useState<OverlayBox[]>([]);

  useEffect(() => {
    const el = containerRef.current;
    if (!el || data.candles.length === 0) return;

    const chart = createChart(el, {
      width: el.clientWidth,
      height,
      layout: {
        background: { type: ColorType.Solid, color: "#090f1a" },
        textColor: "#94a3b8",
        fontSize: 11,
        fontFamily: "var(--font-jetbrains-mono), monospace",
      },
      grid: {
        vertLines: { color: "rgba(148, 163, 184, 0.08)" },
        horzLines: { color: "rgba(148, 163, 184, 0.08)" },
      },
      crosshair: {
        mode: CrosshairMode.Normal,
        vertLine: { color: "rgba(148, 163, 184, 0.35)", labelBackgroundColor: "#1e293b" },
        horzLine: { color: "rgba(148, 163, 184, 0.35)", labelBackgroundColor: "#1e293b" },
      },
      rightPriceScale: {
        borderColor: "rgba(148, 163, 184, 0.16)",
        scaleMargins: { top: 0.08, bottom: 0.25 },
      },
      timeScale: {
        borderColor: "rgba(148, 163, 184, 0.16)",
        timeVisible: true,
        secondsVisible: false,
        tickMarkFormatter: (time: Time) => {
          const d = new Date(Number(time) * 1000);
          return new Intl.DateTimeFormat("en-IN", {
            timeZone: "Asia/Kolkata",
            hour: "2-digit",
            minute: "2-digit",
            hour12: false,
          }).format(d);
        },
      },
      localization: {
        timeFormatter: (time: Time) => {
          const d = new Date(Number(time) * 1000);
          return `${new Intl.DateTimeFormat("en-IN", {
            timeZone: "Asia/Kolkata",
            day: "2-digit",
            month: "short",
            hour: "2-digit",
            minute: "2-digit",
            hour12: false,
          }).format(d)} IST`;
        },
      },
    });
    chartRef.current = chart;

    // 1. Volume histogram (bottom panel)
    const volumeSeries = chart.addHistogramSeries({
      priceFormat: { type: "volume" },
      priceScaleId: "volume",
      lastValueVisible: false,
      priceLineVisible: false,
    });
    chart.priceScale("volume").applyOptions({
      scaleMargins: { top: 0.8, bottom: 0 },
    });
    volumeSeries.setData(
      data.candles
        .filter((c) => c.volume !== null && Number.isFinite(c.volume))
        .map((c) => ({
          time: c.time as Time,
          value: c.volume as number,
          color: c.close >= c.open ? "rgba(16, 185, 129, 0.35)" : "rgba(239, 68, 68, 0.35)",
        }))
    );

    // 2. Main Candlesticks
    const candleSeries = chart.addCandlestickSeries({
      upColor: "#10b981",
      downColor: "#ef4444",
      wickUpColor: "#10b981",
      wickDownColor: "#ef4444",
      borderVisible: false,
    });
    candleSeriesRef.current = candleSeries;
    candleSeries.setData(
      data.candles.map((c) => ({
        time: c.time as Time,
        open: c.open,
        high: c.high,
        low: c.low,
        close: c.close,
      }))
    );

    // 3. Markers (Breakout FVG, Retest, BUY, SELL, INV, EXP)
    if (data.markers.length > 0) {
      const sortedMarkers: SeriesMarker<Time>[] = [...data.markers]
        .sort((a, b) => a.time - b.time)
        .map((m) => ({
          time: m.time as Time,
          position: m.position,
          color: m.color,
          shape: m.shape,
          text: m.text,
        }));
      candleSeries.setMarkers(sortedMarkers);
    }

    // 4. ORB High / Low lines (matching Pine plot.style_linebr after opening range)
    const orbHighData = data.candles
      .filter((c) => c.orb_high !== null)
      .map((c) => ({ time: c.time as Time, value: c.orb_high as number }));
    if (orbHighData.length > 0) {
      const s = chart.addLineSeries({
        color: "#10b981",
        lineWidth: 1,
        lineStyle: LineStyle.Dashed,
        priceLineVisible: false,
        lastValueVisible: true,
        title: "OR High",
      });
      s.setData(orbHighData);
    }

    const orbLowData = data.candles
      .filter((c) => c.orb_low !== null)
      .map((c) => ({ time: c.time as Time, value: c.orb_low as number }));
    if (orbLowData.length > 0) {
      const s = chart.addLineSeries({
        color: "#ef4444",
        lineWidth: 1,
        lineStyle: LineStyle.Dashed,
        priceLineVisible: false,
        lastValueVisible: true,
        title: "OR Low",
      });
      s.setData(orbLowData);
    }

    // 5. VWAP line (amber/orange)
    const vwapData = data.candles
      .filter((c) => c.vwap !== null)
      .map((c) => ({ time: c.time as Time, value: c.vwap as number }));
    if (vwapData.length > 0) {
      const s = chart.addLineSeries({
        color: "#f59e0b",
        lineWidth: 2,
        priceLineVisible: false,
        lastValueVisible: true,
        title: "VWAP",
      });
      s.setData(vwapData);
    }

    // 6. Reference Stop Loss & Target Price Lines
    if (data.stop_loss !== null) {
      candleSeries.createPriceLine({
        price: data.stop_loss,
        color: "#fb7185",
        lineWidth: 1,
        lineStyle: LineStyle.Dotted,
        axisLabelVisible: true,
        title: "Ref SL",
      });
    }
    if (data.target !== null) {
      candleSeries.createPriceLine({
        price: data.target,
        color: "#34d399",
        lineWidth: 1,
        lineStyle: LineStyle.Dotted,
        axisLabelVisible: true,
        title: "Ref Target",
      });
    }

    chart.timeScale().fitContent();

    // Synchronized HTML overlay for shaded FVG zone rectangles
    const updateBoxes = () => {
      const tsApi = chart.timeScale();
      const series = candleSeriesRef.current;
      if (!series || !containerRef.current) return;
      const chartWidth = containerRef.current.clientWidth;
      const next: OverlayBox[] = [];
      data.zones.forEach((z, idx) => {
        const x1Raw = tsApi.timeToCoordinate(z.start_time as Time);
        const x2Raw = tsApi.timeToCoordinate(z.end_time as Time);
        const yTop = series.priceToCoordinate(z.top);
        const yBot = series.priceToCoordinate(z.bottom);
        if (yTop === null || yBot === null) return;
        const left = x1Raw !== null ? Math.max(0, x1Raw) : 0;
        const right = x2Raw !== null ? Math.min(chartWidth - 60, x2Raw) : Math.min(chartWidth - 60, left + 90);
        const w = Math.max(12, right - left);
        const top = Math.min(yTop, yBot);
        const h = Math.max(3, Math.abs(yBot - yTop));
        next.push({
          key: `${z.direction}-${z.start_time}-${idx}`,
          left,
          top,
          width: w,
          height: h,
          direction: z.direction,
          status: z.status,
        });
      });
      setBoxes(next);
    };

    updateBoxes();
    chart.timeScale().subscribeVisibleLogicalRangeChange(updateBoxes);

    const resizeObserver = new ResizeObserver((entries) => {
      for (const entry of entries) {
        const width = Math.max(240, Math.floor(entry.contentRect.width));
        chart.applyOptions({ width });
        updateBoxes();
      }
    });
    resizeObserver.observe(el);

    return () => {
      resizeObserver.disconnect();
      chart.remove();
      chartRef.current = null;
      candleSeriesRef.current = null;
    };
  }, [data, height]);

  if (data.candles.length === 0) {
    return (
      <div
        style={{ height }}
        className="flex flex-col items-center justify-center rounded-lg border border-slate-800/80 bg-[#090f1a] px-4 text-center"
      >
        <p className="text-sm font-medium text-slate-300">No session candles available</p>
        <p className="mt-1 max-w-md text-xs text-slate-500">
          {data.warning || "Yahoo Finance did not return completed candles for this symbol yet."}
        </p>
      </div>
    );
  }

  return (
    <div className="relative w-full overflow-hidden rounded-lg border border-slate-800/80 bg-[#090f1a]">
      <div ref={containerRef} className="w-full" style={{ height }} />

      {/* Translucent FVG Box Overlay */}
      <div className="pointer-events-none absolute inset-0 overflow-hidden">
        {boxes.map((b) => {
          const isBull = b.direction === "BULLISH";
          return (
            <div
              key={b.key}
              style={{
                left: `${b.left}px`,
                top: `${b.top}px`,
                width: `${b.width}px`,
                height: `${b.height}px`,
              }}
              className={`absolute border ${
                isBull
                  ? "border-emerald-400/50 bg-emerald-500/20"
                  : "border-rose-400/50 bg-rose-500/20"
              } ${b.status === "EXPIRED" || b.status === "REJECTED" ? "opacity-45 border-dashed" : ""}`}
            />
          );
        })}
      </div>

      {/* Compact legend */}
      <div className="flex flex-wrap items-center gap-x-4 gap-y-1 border-t border-slate-800/80 bg-[#0b1220] px-3 py-1.5 text-[10px] text-slate-400">
        <span className="inline-flex items-center gap-1">
          <span className="h-0.5 w-3 bg-emerald-500" /> OR High
        </span>
        <span className="inline-flex items-center gap-1">
          <span className="h-0.5 w-3 bg-rose-500" /> OR Low
        </span>
        <span className="inline-flex items-center gap-1">
          <span className="h-0.5 w-3 bg-amber-500" /> VWAP
        </span>
        <span className="inline-flex items-center gap-1">
          <span className="h-2.5 w-3 rounded-sm border border-emerald-400/60 bg-emerald-500/25" /> Bull FVG
        </span>
        <span className="inline-flex items-center gap-1">
          <span className="h-2.5 w-3 rounded-sm border border-rose-400/60 bg-rose-500/25" /> Bear FVG
        </span>
        <span className="inline-flex items-center gap-1">
          <span className="h-0.5 w-3 border-t border-dotted border-rose-400" /> Ref SL
        </span>
        <span className="inline-flex items-center gap-1">
          <span className="h-0.5 w-3 border-t border-dotted border-emerald-400" /> Ref Target
        </span>
      </div>
    </div>
  );
}
