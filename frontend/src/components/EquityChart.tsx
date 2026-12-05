import { AreaSeries, ColorType, createChart, LineSeries } from "lightweight-charts";
import type { IChartApi, ISeriesApi, UTCTimestamp } from "lightweight-charts";
import { useEffect, useRef } from "react";

import type { EquityPoint } from "../api/backtests";

interface EquityChartProps {
  points: EquityPoint[];
}

function toSeconds(iso: string): UTCTimestamp {
  return Math.floor(new Date(iso).getTime() / 1000) as UTCTimestamp;
}

/** Equity line on pane 0, drawdown area (negative %) on pane 1. */
export function EquityChart({ points }: EquityChartProps) {
  const containerRef = useRef<HTMLDivElement | null>(null);
  const chartRef = useRef<IChartApi | null>(null);
  const equityRef = useRef<ISeriesApi<"Line"> | null>(null);
  const drawdownRef = useRef<ISeriesApi<"Area"> | null>(null);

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
      grid: { vertLines: { color: "#111a2c" }, horzLines: { color: "#111a2c" } },
      rightPriceScale: { borderColor: "#1b2740" },
      timeScale: { borderColor: "#1b2740", timeVisible: true },
    });
    chartRef.current = chart;
    equityRef.current = chart.addSeries(LineSeries, {
      color: "#34d399",
      lineWidth: 2,
      priceLineVisible: false,
    });
    drawdownRef.current = chart.addSeries(
      AreaSeries,
      {
        lineColor: "#f43f5e",
        topColor: "rgba(244,63,94,0.35)",
        bottomColor: "rgba(244,63,94,0.02)",
        lineWidth: 1,
        priceLineVisible: false,
        lastValueVisible: false,
      },
      1,
    );
    return () => {
      chart.remove();
      chartRef.current = null;
      equityRef.current = null;
      drawdownRef.current = null;
    };
  }, []);

  useEffect(() => {
    const equity = equityRef.current;
    const drawdown = drawdownRef.current;
    if (equity === null || drawdown === null) {
      return;
    }
    let peak = 0;
    const equityData: { time: UTCTimestamp; value: number }[] = [];
    const drawdownData: { time: UTCTimestamp; value: number }[] = [];
    for (const point of points) {
      peak = Math.max(peak, point.equity);
      const dd = peak > 0 ? ((point.equity - peak) / peak) * 100 : 0;
      const time = toSeconds(point.ts);
      equityData.push({ time, value: point.equity });
      drawdownData.push({ time, value: dd });
    }
    equity.setData(equityData);
    drawdown.setData(drawdownData);
  }, [points]);

  return <div ref={containerRef} className="h-[360px] w-full" data-testid="equity-chart" />;
}
