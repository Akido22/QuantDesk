import { useEffect, useMemo, useState } from "react";
import { Link, useNavigate } from "react-router-dom";

import type {
  OptimizationObjective,
  OptimizationRequest,
  OptimizationSampler,
} from "../api/optimizations";
import type { Timeframe } from "../api/market";
import { Badge } from "../components/ui/Badge";
import { Button } from "../components/ui/Button";
import { Card } from "../components/ui/Card";
import { useI18n } from "../hooks/useI18n";
import { useInstruments } from "../hooks/useMarket";
import { useCreateOptimization, useOptimizationJobs } from "../hooks/useOptimizations";
import { useStrategies } from "../hooks/useSignals";

const SAMPLERS: OptimizationSampler[] = ["random", "optuna", "grid"];
const OBJECTIVES: OptimizationObjective[] = [
  "sharpe",
  "total_return_pct",
  "profit_factor",
  "calmar",
];
const TIMEFRAMES: Timeframe[] = ["1h", "4h", "1d"];

function isoDate(offsetDays: number): string {
  const moment = new Date();
  moment.setUTCDate(moment.getUTCDate() - offsetDays);
  return moment.toISOString().slice(0, 10);
}

export function OptimizationsPage() {
  const { t } = useI18n();
  const navigate = useNavigate();
  const strategies = useStrategies();
  const instruments = useInstruments("1h");
  const jobs = useOptimizationJobs(100);
  const create = useCreateOptimization();

  const [strategyKey, setStrategyKey] = useState("ema_cross");
  const [instrumentId, setInstrumentId] = useState<number | null>(null);
  const [timeframe, setTimeframe] = useState<Timeframe>("1h");
  const [sampler, setSampler] = useState<OptimizationSampler>("random");
  const [objective, setObjective] = useState<OptimizationObjective>("sharpe");
  const [trials, setTrials] = useState(30);
  const [trainDays, setTrainDays] = useState(30);
  const [testDays, setTestDays] = useState(10);
  const [stepDays, setStepDays] = useState(10);
  const [workers, setWorkers] = useState(4);
  const [error, setError] = useState<string | null>(null);

  const funded = useMemo(
    () => (instruments.data ?? []).filter((item) => item.depth.bars > 0),
    [instruments.data],
  );

  useEffect(() => {
    if (instrumentId === null && funded.length > 0) {
      setInstrumentId(funded[0].id);
    }
  }, [funded, instrumentId]);

  const handleRun = (): void => {
    if (instrumentId === null) {
      return;
    }
    setError(null);
    const request: OptimizationRequest = {
      strategy_key: strategyKey,
      instrument_ids: [instrumentId],
      timeframe,
      start: isoDate(180),
      end: isoDate(0),
      objective,
      sampler,
      trials,
      train_days: trainDays,
      test_days: testDays,
      step_days: stepDays,
      anchored: false,
      workers,
      initial_cash: 10_000,
    };
    create.mutate(request, {
      onSuccess: (result) => {
        navigate(`/optimizations/${result.job_id}`);
      },
      onError: (caught) => {
        setError(t("optimizations.form.failed", { message: caught.message }));
      },
    });
  };

  return (
    <div className="flex flex-col gap-5">
      <div>
        <h1 className="text-2xl font-semibold text-white">{t("optimizations.title")}</h1>
        <p className="text-sm text-mist-400">{t("optimizations.subtitle")}</p>
      </div>

      <Card>
        <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
          <label className="flex flex-col gap-1 text-xs text-mist-400">
            {t("optimizations.form.strategy")}
            <select
              value={strategyKey}
              onChange={(event) => {
                setStrategyKey(event.target.value);
              }}
              className="rounded-md border border-ink-600 bg-ink-900 px-2 py-1.5 text-sm text-mist-200"
            >
              {(strategies.data ?? []).map((strategy) => (
                <option key={strategy.key} value={strategy.key}>
                  {strategy.name}
                </option>
              ))}
            </select>
          </label>

          <label className="flex flex-col gap-1 text-xs text-mist-400">
            {t("optimizations.form.instrument")}
            <select
              value={instrumentId ?? ""}
              onChange={(event) => {
                setInstrumentId(Number(event.target.value));
              }}
              className="rounded-md border border-ink-600 bg-ink-900 px-2 py-1.5 text-sm text-mist-200"
            >
              {funded.map((instrument) => (
                <option key={instrument.id} value={instrument.id}>
                  {instrument.symbol} ({instrument.depth.bars})
                </option>
              ))}
            </select>
          </label>

          <label className="flex flex-col gap-1 text-xs text-mist-400">
            {t("optimizations.form.timeframe")}
            <select
              value={timeframe}
              onChange={(event) => {
                setTimeframe(event.target.value as Timeframe);
              }}
              className="rounded-md border border-ink-600 bg-ink-900 px-2 py-1.5 text-sm text-mist-200"
            >
              {TIMEFRAMES.map((item) => (
                <option key={item} value={item}>
                  {item}
                </option>
              ))}
            </select>
          </label>

          <label className="flex flex-col gap-1 text-xs text-mist-400">
            {t("optimizations.form.sampler")}
            <select
              value={sampler}
              onChange={(event) => {
                setSampler(event.target.value as OptimizationSampler);
              }}
              className="rounded-md border border-ink-600 bg-ink-900 px-2 py-1.5 text-sm text-mist-200"
            >
              {SAMPLERS.map((item) => (
                <option key={item} value={item}>
                  {item}
                </option>
              ))}
            </select>
          </label>

          <label className="flex flex-col gap-1 text-xs text-mist-400">
            {t("optimizations.form.objective")}
            <select
              value={objective}
              onChange={(event) => {
                setObjective(event.target.value as OptimizationObjective);
              }}
              className="rounded-md border border-ink-600 bg-ink-900 px-2 py-1.5 text-sm text-mist-200"
            >
              {OBJECTIVES.map((item) => (
                <option key={item} value={item}>
                  {t(`optimizations.objective.${item}`)}
                </option>
              ))}
            </select>
          </label>

          <label className="flex flex-col gap-1 text-xs text-mist-400">
            {t("optimizations.form.trials")}
            <input
              type="number"
              min={1}
              max={2000}
              value={trials}
              onChange={(event) => {
                setTrials(Number(event.target.value));
              }}
              className="rounded-md border border-ink-600 bg-ink-900 px-2 py-1.5 text-sm text-mist-200"
            />
          </label>

          <label className="flex flex-col gap-1 text-xs text-mist-400">
            {t("optimizations.form.workers")}
            <input
              type="number"
              min={1}
              max={8}
              value={workers}
              onChange={(event) => {
                setWorkers(Number(event.target.value));
              }}
              className="rounded-md border border-ink-600 bg-ink-900 px-2 py-1.5 text-sm text-mist-200"
            />
          </label>

          <div className="grid grid-cols-3 gap-2">
            <label className="flex flex-col gap-1 text-xs text-mist-400">
              {t("optimizations.form.train")}
              <input
                type="number"
                min={1}
                value={trainDays}
                onChange={(event) => {
                  setTrainDays(Number(event.target.value));
                }}
                className="rounded-md border border-ink-600 bg-ink-900 px-2 py-1.5 text-sm text-mist-200"
              />
            </label>
            <label className="flex flex-col gap-1 text-xs text-mist-400">
              {t("optimizations.form.test")}
              <input
                type="number"
                min={1}
                value={testDays}
                onChange={(event) => {
                  setTestDays(Number(event.target.value));
                }}
                className="rounded-md border border-ink-600 bg-ink-900 px-2 py-1.5 text-sm text-mist-200"
              />
            </label>
            <label className="flex flex-col gap-1 text-xs text-mist-400">
              {t("optimizations.form.step")}
              <input
                type="number"
                min={1}
                value={stepDays}
                onChange={(event) => {
                  setStepDays(Number(event.target.value));
                }}
                className="rounded-md border border-ink-600 bg-ink-900 px-2 py-1.5 text-sm text-mist-200"
              />
            </label>
          </div>
        </div>

        <div className="mt-4 flex flex-wrap items-center gap-3">
          <Button disabled={create.isPending || instrumentId === null} onClick={handleRun}>
            {create.isPending ? t("optimizations.form.running") : t("optimizations.form.run")}
          </Button>
          <span className="text-xs text-mist-400">{t("optimizations.form.hint")}</span>
        </div>
        {error !== null && (
          <p role="alert" className="mt-3 text-sm text-rose-300">
            {error}
          </p>
        )}
      </Card>

      <Card className="overflow-x-auto p-0">
        {jobs.isLoading && <p className="p-5 text-sm text-mist-400">{t("common.loading")}</p>}
        {jobs.data !== undefined && jobs.data.length === 0 && (
          <p className="p-5 text-sm text-mist-400">{t("optimizations.list.empty")}</p>
        )}
        {jobs.data !== undefined && jobs.data.length > 0 && (
          <table className="w-full min-w-[980px] text-left text-sm">
            <thead className="border-b border-ink-700/70 text-[11px] uppercase tracking-wider text-mist-400">
              <tr>
                <th className="px-4 py-3 font-medium">#</th>
                <th className="px-4 py-3 font-medium">{t("optimizations.column.strategy")}</th>
                <th className="px-4 py-3 font-medium">{t("optimizations.column.period")}</th>
                <th className="px-4 py-3 font-medium">{t("optimizations.column.sampler")}</th>
                <th className="px-4 py-3 font-medium">{t("optimizations.column.progress")}</th>
                <th className="px-4 py-3 font-medium">{t("optimizations.column.oos")}</th>
                <th className="px-4 py-3 font-medium">{t("optimizations.column.status")}</th>
                <th className="px-4 py-3 text-right font-medium">{t("optimizations.column.open")}</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-ink-700/60">
              {jobs.data.map((job) => {
                const oosSharpe = job.metrics?.aggregate_oos as
                  | Record<string, number>
                  | undefined;
                return (
                  <tr key={job.job_id} className="align-top">
                    <td className="px-4 py-3 font-mono text-xs text-mist-400">{job.job_id}</td>
                    <td className="px-4 py-3 text-mist-200">{job.strategy_key}</td>
                    <td className="px-4 py-3 font-mono text-xs text-mist-400">
                      {job.period.start} — {job.period.end}
                    </td>
                    <td className="px-4 py-3 font-mono text-xs text-mist-400">
                      {job.sampler} / {job.trials}
                    </td>
                    <td className="px-4 py-3">
                      <div className="flex items-center gap-2">
                        <div className="h-1.5 w-20 overflow-hidden rounded bg-ink-700">
                          <div
                            className="h-full bg-emerald-400"
                            style={{ width: `${job.status_detail.progress_pct}%` }}
                          />
                        </div>
                        <span className="font-mono text-[11px] text-mist-400">
                          {job.status_detail.progress_pct.toFixed(0)}%
                        </span>
                      </div>
                    </td>
                    <td className="px-4 py-3 font-mono text-xs text-mist-200">
                      {oosSharpe?.sharpe_mean !== undefined
                        ? oosSharpe.sharpe_mean.toFixed(2)
                        : "—"}
                    </td>
                    <td className="px-4 py-3">
                      <Badge
                        tone={
                          job.status === "done"
                            ? "success"
                            : job.status === "failed"
                              ? "danger"
                              : job.status === "cancelled"
                                ? "warning"
                                : "info"
                        }
                      >
                        {job.status}
                      </Badge>
                    </td>
                    <td className="px-4 py-3 text-right">
                      <Link
                        to={`/optimizations/${job.job_id}`}
                        className="text-xs text-emerald-300 hover:text-emerald-200"
                      >
                        {t("optimizations.column.open")}
                      </Link>
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        )}
      </Card>
    </div>
  );
}
