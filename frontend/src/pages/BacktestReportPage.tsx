import { useState } from "react";
import { Link, useParams } from "react-router-dom";

import { EquityChart } from "../components/EquityChart";
import { Badge } from "../components/ui/Badge";
import { Button } from "../components/ui/Button";
import { Card } from "../components/ui/Card";
import { useBacktestReport, useDownloadTrades } from "../hooks/useBacktests";
import { useI18n } from "../hooks/useI18n";
import { fetchBacktestPdf } from "../api/backtests";
import { formatTs } from "../lib/format";

export function BacktestReportPage() {
  const { t } = useI18n();
  const params = useParams<{ runId: string }>();
  const runId = Number(params.runId);
  const report = useBacktestReport(runId);
  const download = useDownloadTrades();
  const [pdfPending, setPdfPending] = useState(false);
  const [pdfError, setPdfError] = useState<string | null>(null);

  const handleDownload = (): void => {
    download.mutate(runId, {
      onSuccess: (blob) => {
        const url = URL.createObjectURL(blob);
        const anchor = document.createElement("a");
        anchor.href = url;
        anchor.download = `backtest-${runId}-trades.csv`;
        anchor.click();
        URL.revokeObjectURL(url);
      },
    });
  };

  const handlePdf = (): void => {
    setPdfPending(true);
    setPdfError(null);
    void fetchBacktestPdf(runId)
      .then((blob) => {
        const url = URL.createObjectURL(blob);
        const anchor = document.createElement("a");
        anchor.href = url;
        anchor.download = `backtest-${runId}.pdf`;
        anchor.click();
        URL.revokeObjectURL(url);
      })
      .catch((caught: unknown) => {
        setPdfError(caught instanceof Error ? caught.message : String(caught));
      })
      .finally(() => {
        setPdfPending(false);
      });
  };

  if (report.isLoading) {
    return <p className="text-sm text-mist-400">{t("common.loading")}</p>;
  }
  if (report.isError || report.data === undefined) {
    return (
      <div className="flex flex-col gap-3">
        <Link to="/backtests" className="text-xs text-mist-400 hover:text-mist-200">
          ← {t("common.back")}
        </Link>
        <p className="text-sm text-rose-300">
          {report.error?.message ?? t("backtests.report.missing")}
        </p>
      </div>
    );
  }

  const data = report.data;
  const metrics = data.metrics;
  const symbol = data.instruments.map((item) => item.symbol).join(", ");
  const cards: { key: keyof typeof metrics; label: string; format: (value: number) => string }[] = [
    { key: "total_return_pct", label: t("backtests.metric.return"), format: (v) => `${v.toFixed(2)}%` },
    { key: "cagr_pct", label: t("backtests.metric.cagr"), format: (v) => `${v.toFixed(2)}%` },
    { key: "max_drawdown_pct", label: t("backtests.metric.dd"), format: (v) => `${v.toFixed(2)}%` },
    { key: "sharpe", label: t("backtests.metric.sharpe"), format: (v) => v.toFixed(2) },
    { key: "sortino", label: t("backtests.metric.sortino"), format: (v) => v.toFixed(2) },
    { key: "calmar", label: t("backtests.metric.calmar"), format: (v) => v.toFixed(2) },
    { key: "win_rate_pct", label: t("backtests.metric.winrate"), format: (v) => `${v.toFixed(1)}%` },
    { key: "profit_factor", label: t("backtests.metric.pf"), format: (v) => v.toFixed(2) },
    { key: "trades", label: t("backtests.metric.trades"), format: (v) => String(v) },
    { key: "fees_paid", label: t("backtests.metric.fees"), format: (v) => v.toFixed(2) },
    { key: "exposure_pct", label: t("backtests.metric.exposure"), format: (v) => `${v.toFixed(1)}%` },
    { key: "turnover_pct", label: t("backtests.metric.turnover"), format: (v) => `${v.toFixed(0)}%` },
  ];

  return (
    <div className="flex flex-col gap-5">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <Link to="/backtests" className="text-xs text-mist-400 hover:text-mist-200">
            ← {t("common.back")}
          </Link>
          <h1 className="mt-1 flex flex-wrap items-center gap-2 text-2xl font-semibold text-white">
            {t("backtests.report.title", { id: data.run_id })}
            <Badge tone="info">{data.strategy.key}</Badge>
            <Badge tone="neutral">{data.timeframe}</Badge>
          </h1>
          <p className="text-sm text-mist-400">
            {symbol} · {data.period.start} — {data.period.end} · {data.bars_processed}{" "}
            {t("backtests.report.bars")}
          </p>
        </div>
        <div className="flex flex-col items-end gap-2">
          <div className="flex gap-2">
            <Button variant="ghost" disabled={download.isPending} onClick={handleDownload}>
              {t("backtests.report.export")}
            </Button>
            <Button variant="ghost" disabled={pdfPending} onClick={handlePdf}>
              {t("backtests.report.pdf")}
            </Button>
          </div>
          {pdfError !== null && <p className="text-xs text-rose-300">{pdfError}</p>}
          <p className="font-mono text-[11px] text-mist-400">
            hash: {data.result_hash} · {data.duration_ms.toFixed(0)} ms
          </p>
        </div>
      </div>

      <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
        {cards.map((card) => {
          const value = Number(metrics[card.key] ?? 0);
          const tone =
            card.key === "max_drawdown_pct" || card.key === "fees_paid" ? "text-rose-300" : "text-white";
          return (
            <div key={card.key} className="rounded-lg border border-ink-700/70 bg-ink-900/70 p-3">
              <p className="text-[11px] uppercase tracking-wide text-mist-400">{card.label}</p>
              <p className={`mt-1 font-mono text-lg ${tone}`}>{card.format(value)}</p>
            </div>
          );
        })}
      </div>

      <Card className="p-3">
        <EquityChart points={data.equity} />
        <p className="mt-2 px-1 text-[11px] text-mist-400">{t("backtests.report.equityHint")}</p>
      </Card>

      <Card className="overflow-x-auto p-0">
        <div className="flex items-center justify-between px-4 py-3">
          <h2 className="text-base font-semibold text-white">{t("backtests.report.trades")}</h2>
          <span className="text-xs text-mist-400">
            {t("backtests.report.tradesCount", { count: data.trades.length })}
          </span>
        </div>
        {data.trades.length === 0 ? (
          <p className="px-4 pb-4 text-sm text-mist-400">{t("backtests.report.noTrades")}</p>
        ) : (
          <table className="w-full min-w-[900px] text-left text-sm">
            <thead className="border-y border-ink-700/70 text-[11px] uppercase tracking-wider text-mist-400">
              <tr>
                <th className="px-4 py-2 font-medium">{t("backtests.trade.entry")}</th>
                <th className="px-4 py-2 font-medium">{t("backtests.trade.exit")}</th>
                <th className="px-4 py-2 font-medium">{t("backtests.trade.qty")}</th>
                <th className="px-4 py-2 font-medium">{t("backtests.trade.levels")}</th>
                <th className="px-4 py-2 font-medium">{t("backtests.trade.pnl")}</th>
                <th className="px-4 py-2 font-medium">{t("backtests.trade.pct")}</th>
                <th className="px-4 py-2 font-medium">{t("backtests.trade.bars")}</th>
                <th className="px-4 py-2 font-medium">{t("backtests.trade.reason")}</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-ink-700/60">
              {data.trades.slice(0, 200).map((trade) => (
                <tr key={`${trade.entry_ts}-${trade.exit_ts}-${trade.qty}`}>
                  <td className="px-4 py-2 font-mono text-xs text-mist-400">{formatTs(trade.entry_ts)}</td>
                  <td className="px-4 py-2 font-mono text-xs text-mist-400">{formatTs(trade.exit_ts)}</td>
                  <td className="px-4 py-2 font-mono text-xs text-mist-200">{trade.qty.toFixed(4)}</td>
                  <td className="px-4 py-2 font-mono text-xs text-mist-200">
                    {trade.entry_price.toFixed(4)} → {trade.exit_price.toFixed(4)}
                  </td>
                  <td
                    className={`px-4 py-2 font-mono text-xs ${
                      trade.pnl >= 0 ? "text-emerald-300" : "text-rose-300"
                    }`}
                  >
                    {trade.pnl.toFixed(2)}
                  </td>
                  <td
                    className={`px-4 py-2 font-mono text-xs ${
                      trade.pnl_pct >= 0 ? "text-emerald-300" : "text-rose-300"
                    }`}
                  >
                    {trade.pnl_pct.toFixed(2)}%
                  </td>
                  <td className="px-4 py-2 font-mono text-xs text-mist-400">{trade.bars_held}</td>
                  <td className="px-4 py-2 text-xs text-mist-400">{trade.exit_reason}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </Card>
    </div>
  );
}
