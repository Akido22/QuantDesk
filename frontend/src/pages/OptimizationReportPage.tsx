import { Link, useParams } from "react-router-dom";

import { Badge } from "../components/ui/Badge";
import { Button } from "../components/ui/Button";
import { Card } from "../components/ui/Card";
import { useI18n } from "../hooks/useI18n";
import {
  useCancelOptimization,
  useDownloadOptimizationTrials,
  useOptimizationJob,
  useOptimizationReport,
} from "../hooks/useOptimizations";

function number(value: number | undefined, digits = 2): string {
  return value === undefined ? "—" : value.toFixed(digits);
}

export function OptimizationReportPage() {
  const { t } = useI18n();
  const params = useParams<{ jobId: string }>();
  const jobId = Number(params.jobId);
  const job = useOptimizationJob(jobId);
  const report = useOptimizationReport(jobId);
  const cancel = useCancelOptimization();
  const download = useDownloadOptimizationTrials();

  const handleDownload = (): void => {
    download.mutate(jobId, {
      onSuccess: (blob) => {
        const url = URL.createObjectURL(blob);
        const anchor = document.createElement("a");
        anchor.href = url;
        anchor.download = `optimization-${jobId}-trials.csv`;
        anchor.click();
        URL.revokeObjectURL(url);
      },
    });
  };

  if (job.isLoading) {
    return <p className="text-sm text-mist-400">{t("common.loading")}</p>;
  }
  if (job.isError || job.data === undefined) {
    return (
      <div className="flex flex-col gap-3">
        <Link to="/optimizations" className="text-xs text-mist-400 hover:text-mist-200">
          ← {t("common.back")}
        </Link>
        <p className="text-sm text-rose-300">
          {job.error?.message ?? t("optimizations.report.missing")}
        </p>
      </div>
    );
  }

  const data = job.data;
  const detail = data.status_detail;
  const running = data.status === "queued" || data.status === "running";
  const aggregate = (report.data?.aggregate_oos ?? {}) as Record<string, number>;
  const multiple = (report.data?.multiple_testing ?? {}) as Record<string, string | number>;

  return (
    <div className="flex flex-col gap-5">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <Link to="/optimizations" className="text-xs text-mist-400 hover:text-mist-200">
            ← {t("common.back")}
          </Link>
          <h1 className="mt-1 flex flex-wrap items-center gap-2 text-2xl font-semibold text-white">
            {t("optimizations.report.title", { id: data.job_id })}
            <Badge tone="info">{data.strategy_key}</Badge>
            <Badge tone="neutral">{data.timeframe}</Badge>
            <Badge
              tone={
                data.status === "done"
                  ? "success"
                  : data.status === "failed"
                    ? "danger"
                    : data.status === "cancelled"
                      ? "warning"
                      : "info"
              }
            >
              {data.status}
            </Badge>
          </h1>
          <p className="text-sm text-mist-400">
            {data.sampler} · {data.trials} trials · {data.train_days}/{data.test_days}/
            {data.step_days} d · {data.period.start} — {data.period.end}
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          {running && (
            <Button
              variant="ghost"
              disabled={cancel.isPending || detail.cancel_requested}
              onClick={() => {
                cancel.mutate(data.job_id);
              }}
            >
              {detail.cancel_requested
                ? t("optimizations.report.cancelRequested")
                : t("optimizations.report.cancel")}
            </Button>
          )}
          {data.status === "done" && (
            <Button variant="ghost" disabled={download.isPending} onClick={handleDownload}>
              {t("optimizations.report.export")}
            </Button>
          )}
        </div>
      </div>

      {running && (
        <Card>
          <div className="flex items-center justify-between text-sm text-mist-200">
            <span>{t("optimizations.report.progress")}</span>
            <span className="font-mono text-xs text-mist-400">
              {detail.progress_done} / {detail.progress_total} · {detail.elapsed_seconds}s
            </span>
          </div>
          <div className="mt-2 h-2 w-full overflow-hidden rounded bg-ink-700">
            <div
              className="h-full bg-emerald-400 transition-all"
              style={{ width: `${detail.progress_pct}%` }}
            />
          </div>
        </Card>
      )}

      {data.status === "failed" && (
        <Card>
          <p className="text-sm text-rose-300">{data.error ?? t("optimizations.report.failed")}</p>
        </Card>
      )}

      {data.status === "cancelled" && (
        <Card>
          <p className="text-sm text-amber-300">{t("optimizations.report.cancelled")}</p>
        </Card>
      )}

      {data.status === "done" && report.data !== undefined && (
        <>
          <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
            {[
              {
                label: t("optimizations.metric.windows"),
                value: `${report.data.windows_count - report.data.skipped_windows}/${report.data.windows_count}`,
                tone: "text-white",
              },
              {
                label: t("optimizations.metric.oosSharpe"),
                value: number(aggregate.sharpe_mean),
                tone: "text-white",
              },
              {
                label: t("optimizations.metric.oosReturn"),
                value: `${number(aggregate.total_return_pct_mean)}%`,
                tone: "text-white",
              },
              {
                label: t("optimizations.metric.positiveShare"),
                value: `${number(aggregate.positive_oos_share_pct, 1)}%`,
                tone: "text-white",
              },
              {
                label: t("optimizations.metric.trials"),
                value: String(report.data.trials_total),
                tone: "text-white",
              },
              {
                label: t("optimizations.metric.expectedMax"),
                value: number(Number(multiple.expected_max_sharpe_under_null)),
                tone: "text-amber-300",
              },
              {
                label: t("optimizations.metric.bonferroni"),
                value: String(multiple.bonferroni_alpha ?? "—"),
                tone: "text-amber-300",
              },
              {
                label: t("optimizations.metric.isOosGap"),
                value: number(Number(multiple.is_minus_oos)),
                tone: "text-rose-300",
              },
            ].map((card) => (
              <div key={card.label} className="rounded-lg border border-ink-700/70 bg-ink-900/70 p-3">
                <p className="text-[11px] uppercase tracking-wide text-mist-400">{card.label}</p>
                <p className={`mt-1 font-mono text-lg ${card.tone}`}>{card.value}</p>
              </div>
            ))}
          </div>

          <Card className="p-4">
            <p className="text-sm text-mist-300">
              {String(multiple.note ?? t("optimizations.report.noteFallback"))}
            </p>
          </Card>

          <Card className="overflow-x-auto p-0">
            <div className="px-4 py-3">
              <h2 className="text-base font-semibold text-white">
                {t("optimizations.report.windows")}
              </h2>
            </div>
            <table className="w-full min-w-[980px] text-left text-sm">
              <thead className="border-y border-ink-700/70 text-[11px] uppercase tracking-wider text-mist-400">
                <tr>
                  <th className="px-4 py-2 font-medium">{t("optimizations.window.index")}</th>
                  <th className="px-4 py-2 font-medium">{t("optimizations.window.is")}</th>
                  <th className="px-4 py-2 font-medium">{t("optimizations.window.oos")}</th>
                  <th className="px-4 py-2 font-medium">{t("optimizations.window.isSharpe")}</th>
                  <th className="px-4 py-2 font-medium">{t("optimizations.window.oosSharpe")}</th>
                  <th className="px-4 py-2 font-medium">{t("optimizations.window.isReturn")}</th>
                  <th className="px-4 py-2 font-medium">{t("optimizations.window.oosReturn")}</th>
                  <th className="px-4 py-2 font-medium">{t("optimizations.window.trades")}</th>
                  <th className="px-4 py-2 font-medium">{t("optimizations.window.params")}</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-ink-700/60">
                {report.data.windows.map((window) => (
                  <tr key={window.index}>
                    <td className="px-4 py-2 font-mono text-xs text-mist-400">{window.index}</td>
                    <td className="px-4 py-2 font-mono text-[11px] text-mist-400">
                      {window.is.start.slice(0, 10)} — {window.is.end.slice(0, 10)}
                    </td>
                    <td className="px-4 py-2 font-mono text-[11px] text-mist-400">
                      {window.oos.start.slice(0, 10)} — {window.oos.end.slice(0, 10)}
                    </td>
                    <td className="px-4 py-2 font-mono text-xs text-mist-200">
                      {number(window.is_metrics?.sharpe)}
                    </td>
                    <td className="px-4 py-2 font-mono text-xs text-mist-200">
                      {window.skipped ? "—" : number(window.oos_metrics?.sharpe)}
                    </td>
                    <td className="px-4 py-2 font-mono text-xs text-mist-200">
                      {number(window.is_metrics?.total_return_pct)}%
                    </td>
                    <td className="px-4 py-2 font-mono text-xs text-mist-200">
                      {window.skipped ? "—" : `${number(window.oos_metrics?.total_return_pct)}%`}
                    </td>
                    <td className="px-4 py-2 font-mono text-xs text-mist-400">
                      {window.is_metrics?.trades ?? "—"} / {window.oos_metrics?.trades ?? "—"}
                    </td>
                    <td className="px-4 py-2 font-mono text-[11px] text-mist-400">
                      {window.skipped
                        ? window.reason
                        : JSON.stringify(window.best_params ?? {})}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </Card>
        </>
      )}
    </div>
  );
}
