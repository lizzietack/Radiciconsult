"use client";
import { CandlestickSeries, ColorType, createChart, type IChartApi, type UTCTimestamp } from "lightweight-charts";
import { useEffect, useRef } from "react";
import type { CandleSeries } from "@/lib/types";

/** Candles are stored and plotted in UTC. Africa/Accra is UTC+0 all year, so axis times equal Accra time. */
export function CandleChart({ series }: { series: CandleSeries }) {
  const el = useRef<HTMLDivElement>(null);
  const chart = useRef<IChartApi | null>(null);

  useEffect(() => {
    if (!el.current) return;
    const c = createChart(el.current, {
      autoSize: true,
      layout: { background: { type: ColorType.Solid, color: "#0b0f15" }, textColor: "#94a3b8" },
      grid: { vertLines: { color: "#161c26" }, horzLines: { color: "#161c26" } },
      timeScale: { timeVisible: true, secondsVisible: false, borderColor: "#222a37" },
      rightPriceScale: { borderColor: "#222a37" },
    });
    chart.current = c;
    return () => { c.remove(); chart.current = null; };
  }, []);

  useEffect(() => {
    const c = chart.current;
    if (!c) return;
    const s = c.addSeries(CandlestickSeries, {
      upColor: "#22c55e", downColor: "#ef4444", wickUpColor: "#22c55e", wickDownColor: "#ef4444", borderVisible: false,
    });
    s.setData(series.candles.map((k) => ({
      time: Math.floor(new Date(k.ts).getTime() / 1000) as UTCTimestamp,
      open: k.open, high: k.high, low: k.low, close: k.close,
    })));
    c.timeScale().fitContent();
    return () => { c.removeSeries(s); };
  }, [series]);

  return <div ref={el} data-testid="candle-chart" className="h-[460px] w-full" />;
}
