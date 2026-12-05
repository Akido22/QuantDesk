import {
  CandlestickSeries,
  ColorType,
  createChart,
  HistogramSeries,
  LineSeries,
  LineStyle,
} from "lightweight-charts";
import type { IChartApi, ISeriesApi, UTCTimestamp } from "lightweight-charts";
import { useEffect, useRef } from "react";

import type { BarPoint } from "../api/market";

export interface OverlaySeries {
  key: string;
  color: string;
  values: (number | null)[];
  dashed?: boolean;
}

interface PriceChartProps {
  bars: BarPoint[];
  overlays: OverlaySeries[];
  rsi: (number | null)[];
}

const UP = "#10b981";
const DOWN = "#f43f5e";

function toSeconds(iso: string): UTCTimestamp {
  return Math.floor(new Date(iso).getTime() / 1000) as UTCTimestamp;
}

function lineData(bars: BarPoint[], values: (number | null)[]) {
  const points: { time: UTCTimestamp; value: number }[] = [];
  bars.forEach((bar, index) => {
    const value = values[index];
    if (value !== null && value !== undefined && Number.isFinite(value)) {
      points.push({ time: toSeconds(bar.ts), value });
    }
  });
  return points;
}

/**
 * Candles + volume on pane 0, EMA/Bollinger overlays, RSI on pane 1.
 * lightweight-charts only (frontend/AGENTS.md): no other chart library.
 */
export function PriceChart({ bars, overlays, rsi }: PriceChartProps) {
  const containerRef = useRef<HTMLDivElement | null>(null);
  const chartRef = useRef<IChartApi | null>(null);
  const candleRef = useRef<ISeriesApi<"Candlestick"> | null>(null);
  const volumeRef = useRef<ISeriesApi<"Histogram"> | null>(null);
  const overlayRefs = useRef<Map<string, ISeriesApi<"Line">>>(new Map());
  const rsiRef = useRef<ISeriesApi<"Line"> | null>(null);

  useEffect(() => {
    const container = containerRef.current;
    if (container === null) {
      return;
    }
    const chart = createChart(container, {
      autoSize: true,
      layout: {
        background: { type: ColorType.Solid, color: "#0a101c" },
        textColor: "#8ea0bd",
        panes: { separatorColor: "#1b2740", separatorHoverColor: "#2a3a5c" },
      },
      grid: {
        vertLines: { color: "#111a2c" },
        horzLines: { color: "#111a2c" },
      },
      rightPriceScale: { borderColor: "#1b2740" },
      timeScale: { borderColor: "#1b2740", timeVisible: true, secondsVisible: false },
      crosshair: { mode: 0 },
    });
    chartRef.current = chart;

    candleRef.current = chart.addSeries(CandlestickSeries, {
      upColor: UP,
      downColor: DOWN,
      borderVisible: false,
      wickUpColor: UP,
      wickDownColor: DOWN,
    });
    volumeRef.current = chart.addSeries(HistogramSeries, {
      priceScaleId: "volume",
      priceFormat: { type: "volume" },
      color: "#2a3a5c",
    });
    chart.priceScale("volume").applyOptions({
      scaleMargins: { top: 0.8, bottom: 0 },
    });
    rsiRef.current = chart.addSeries(
      LineSeries,
      { color: "#38bdf8", lineWidth: 1, priceLineVisible: false, lastValueVisible: true },
      1,
    );

    return () => {
      chart.remove();
      chartRef.current = null;
      candleRef.current = null;
      volumeRef.current = null;
      rsiRef.current = null;
      overlayRefs.current.clear();
    };
  }, []);

  useEffect(() => {
    const candles = candleRef.current;
    const volume = volumeRef.current;
    if (candles === null || volume === null) {
      return;
    }
    candles.setData(
      bars.map((bar) => ({
        time: toSeconds(bar.ts),
        open: bar.open,
        high: bar.high,
        low: bar.low,
        close: bar.close,
      })),
    );
    volume.setData(
      bars.map((bar) => ({
        time: toSeconds(bar.ts),
        value: bar.volume ?? 0,
        color: bar.close >= bar.open ? "rgba(16,185,129,0.35)" : "rgba(244,63,94,0.35)",
      })),
    );
  }, [bars]);

  useEffect(() => {
    const chart = chartRef.current;
    if (chart === null) {
      return;
    }
    const active = new Set(overlays.map((overlay) => overlay.key));
    for (const [key, series] of overlayRefs.current.entries()) {
      if (!active.has(key)) {
        chart.removeSeries(series);
        overlayRefs.current.delete(key);
      }
    }
    for (const overlay of overlays) {
      let series = overlayRefs.current.get(overlay.key);
      if (series === undefined) {
        series = chart.addSeries(LineSeries, {
          color: overlay.color,
          lineWidth: 1,
          priceLineVisible: false,
          lastValueVisible: false,
          lineStyle: overlay.dashed === true ? LineStyle.Dashed : LineStyle.Solid,
        });
        overlayRefs.current.set(overlay.key, series);
      }
      series.setData(lineData(bars, overlay.values));
    }
  }, [bars, overlays]);

  useEffect(() => {
    const series = rsiRef.current;
    if (series === null) {
      return;
    }
    series.setData(lineData(bars, rsi));
  }, [bars, rsi]);

  return <div ref={containerRef} className="h-[520px] w-full" data-testid="price-chart" />;
}
