"use client";
import { C } from "@/lib/theme";
import {
  CandlestickSeries, ColorType, LineStyle, createChart, createSeriesMarkers,
  type IChartApi, type SeriesMarker, type UTCTimestamp,
} from "lightweight-charts";
import { useEffect, useRef } from "react";
import type { CandleSeries, ConsensusHistoryItem, TradePlan } from "@/lib/types";

const BUY = new Set(["BUY", "STRONG_BUY"]);
const SELL = new Set(["SELL", "STRONG_SELL"]);
const secs = (iso: string) => Math.floor(new Date(iso).getTime() / 1000);

/** One marker per stored decision, on the bar during which it was made. Directional calls are arrows;
 * a proposal the rules blocked keeps its arrow but is drawn in gold and labelled "blocked". */
export function decisionMarkers(candles: CandleSeries["candles"], decisions: ConsensusHistoryItem[]): SeriesMarker<UTCTimestamp>[] {
  const times = candles.map((k) => secs(k.ts));
  if (!times.length) return [];
  const out: SeriesMarker<UTCTimestamp>[] = [];
  for (const d of decisions) {
    const t = secs(d.created_at);
    if (t < times[0]) continue;
    let i = times.length - 1;
    while (i > 0 && times[i] > t) i--;
    const time = times[i] as UTCTimestamp;
    const proposed = d.pre_veto_decision;
    const blocked = proposed !== d.decision;
    if (BUY.has(proposed)) {
      out.push({ time, position: "belowBar", shape: "arrowUp", color: blocked ? C.warn : C.bull, text: blocked ? "BUY blocked" : d.decision.replace("_", " ") });
    } else if (SELL.has(proposed)) {
      out.push({ time, position: "aboveBar", shape: "arrowDown", color: blocked ? C.warn : C.bear, text: blocked ? "SELL blocked" : d.decision.replace("_", " ") });
    } else {
      out.push({ time, position: "aboveBar", shape: "circle", color: "#64748b", size: 0.5 });
    }
  }
  return out.sort((a, b) => a.time - b.time);
}

/** Candles are stored and plotted in UTC. Africa/Accra is UTC+0 all year, so axis times equal Accra time. */
export function CandleChart({ series, plan, approved = false, decisions = [] }: {
  series: CandleSeries; plan?: TradePlan | null; approved?: boolean; decisions?: ConsensusHistoryItem[];
}) {
  const el = useRef<HTMLDivElement>(null);
  const chart = useRef<IChartApi | null>(null);

  useEffect(() => {
    if (!el.current) return;
    const c = createChart(el.current, {
      autoSize: true,
      layout: { background: { type: ColorType.Solid, color: C.bg }, textColor: C.text, fontFamily: "Fira Code, ui-monospace, monospace", fontSize: 11 },
      grid: { vertLines: { color: C.grid }, horzLines: { color: C.grid } },
      timeScale: { timeVisible: true, secondsVisible: false, borderColor: C.border },
      rightPriceScale: { borderColor: C.border },
    });
    chart.current = c;
    return () => { c.remove(); chart.current = null; };
  }, []);

  useEffect(() => {
    const c = chart.current;
    if (!c) return;
    const s = c.addSeries(CandlestickSeries, {
      // Hollow up, filled down: direction does not depend on colour alone.
      upColor: "rgba(0,0,0,0)", downColor: C.bear, borderVisible: true, borderUpColor: C.bull, borderDownColor: C.bear,
      wickUpColor: C.bull, wickDownColor: C.bear,
    });
    s.setData(series.candles.map((k) => ({
      time: secs(k.ts) as UTCTimestamp, open: k.open, high: k.high, low: k.low, close: k.close,
    })));
    if (plan) {
      // A vetoed plan is drawn dashed: it shows what was proposed, not a position.
      const style = approved ? LineStyle.Solid : LineStyle.Dashed;
      const tag = approved ? "" : " (not approved)";
      s.createPriceLine({ price: plan.entry, color: "#cbd5e1", lineWidth: 1, lineStyle: style, axisLabelVisible: true, title: `entry${tag}` });
      s.createPriceLine({ price: plan.stop, color: C.bear, lineWidth: 1, lineStyle: style, axisLabelVisible: true, title: "stop" });
      if (plan.target != null) {
        s.createPriceLine({ price: plan.target, color: C.bull, lineWidth: 1, lineStyle: style, axisLabelVisible: true, title: "target" });
      }
    }
    const markers = createSeriesMarkers(s, decisionMarkers(series.candles, decisions));
    c.timeScale().fitContent();
    return () => { markers.detach(); c.removeSeries(s); };
  }, [series, plan, approved, decisions]);

  return <div ref={el} data-testid="candle-chart" className="h-[460px] w-full" />;
}
