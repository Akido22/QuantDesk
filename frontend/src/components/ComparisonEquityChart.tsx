import { ColorType, createChart, LineSeries } from "lightweight-charts";
import type { IChartApi, ISeriesApi, UTCTimestamp } from "lightweight-charts";
import { useEffect, useRef } from "react";

import type { ComparisonEquity } from "../api/backtests";

const COLORS = ["#34d399", "#60a5fa", "#f59e0b", "#f472b6", "#a78bfa"];

function toSeconds(iso: string): UTCTimestamp {
  return Math.floor(new Date(iso).getTime() / 1000) as UTCTimestamp;
}

export function ComparisonEquityChart({ series }: { series: ComparisonEquity[] }) {
  const containerRef = useRef<HTMLDivElement | null>(null);
  const chartRef = useRef<IChartApi | null>(null);
  const seriesRef = useRef<ISeriesApi<"Line">[]>([]);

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
      },
      grid: { vertLines: { color: "#111a2c" }, horzLines: { color: "#111a2c" } },
      rightPriceScale: { borderColor: "#1b2740" },
      timeScale: { borderColor: "#1b2740", timeVisible: true },
    });
    chartRef.current = chart;
    return () => {
      chart.remove();
      chartRef.current = null;
      seriesRef.current = [];
    };
  }, []);

  useEffect(() => {
    const chart = chartRef.current;
    if (chart === null) {
      return;
    }
    for (const line of seriesRef.current) {
      chart.removeSeries(line);
    }
    seriesRef.current = series.map((item, index) => {
      const line = chart.addSeries(LineSeries, {
        color: COLORS[index % COLORS.length],
        lineWidth: 2,
        priceLineVisible: false,
        title: `#${item.run_id} ${item.strategy_key ?? ""}`,
      });
      const points = item.equity;
      const first = points.length > 0 ? points[0].equity : 0;
      line.setData(
        first > 0
          ? points.map((point) => ({
              time: toSeconds(point.ts),
              value: (point.equity / first - 1) * 100,
            }))
          : [],
      );
      return line;
    });
  }, [series]);

  return <div ref={containerRef} className="h-[320px] w-full" data-testid="comparison-equity-chart" />;
}
