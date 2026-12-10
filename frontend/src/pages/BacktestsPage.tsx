import { useEffect, useMemo, useState } from "react";
import { Link, useNavigate } from "react-router-dom";

import type {
  BacktestAllocation,
  BacktestListItem,
  BacktestRequest,
} from "../api/backtests";
import type { Timeframe } from "../api/market";
import { ComparisonEquityChart } from "../components/ComparisonEquityChart";
import { Badge } from "../components/ui/Badge";
import { Button } from "../components/ui/Button";
import { Card } from "../components/ui/Card";
import {
  useBacktestComparison,
  useComparisonEquity,
  useBacktestRuns,
  useRunBacktest,
} from "../hooks/useBacktests";
import { useI18n } from "../hooks/useI18n";
import { useInstruments } from "../hooks/useMarket";
import { useStrategies } from "../hooks/useSignals";

const PERIODS = [30, 90, 180, 365] as const;
const TIMEFRAMES: Timeframe[] = ["1h", "4h", "1d"];

function isoDate(offsetDays: number): string {
  const moment = new Date();
  moment.setUTCDate(moment.getUTCDate() - offsetDays);
  return moment.toISOString().slice(0, 10);
}

function percent(value: number | undefined): string {
  return value === undefined ? "—" : `${value.toFixed(2)}%`;
}

export function BacktestsPage() {
  const { t } = useI18n();
  const navigate = useNavigate();
  const strategies = useStrategies();
  const instruments = useInstruments("1h");
  const runs = useBacktestRuns(100);
  const runBacktest = useRunBacktest();

  const [strategyKey, setStrategyKey] = useState("ema_cross");
  const [instrumentId, setInstrumentId] = useState<number | null>(null);
  const [timeframe, setTimeframe] = useState<Timeframe>("1h");
  const [periodDays, setPeriodDays] = useState<number>(90);
  const [initialCash, setInitialCash] = useState(10_000);
  const [commission, setCommission] = useState(5);
  const [spread, setSpread] = useState(2);
  const [slippage, setSlippage] = useState(1);
  const [allowShorts, setAllowShorts] = useState(false);
  const [mode, setMode] = useState<"single" | "portfolio">("single");
  const [allocations, setAllocations] = useState<BacktestAllocation[]>([]);
  const [selected, setSelected] = useState<number[]>([]);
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

  useEffect(() => {
    if (mode !== "portfolio" || allocations.length >= 2 || funded.length < 2) {
      return;
    }
    const keys = (strategies.data ?? []).map((item) => item.key);
    const picks = funded.slice(0, 2);
    setAllocations(
      picks.map((instrument, index) => ({
        instrument_id: instrument.id,
        strategy_key: keys[index % Math.max(keys.length, 1)] ?? "ema_cross",
        weight_pct: Math.floor(100 / picks.length),
      })),
    );
  }, [mode, allocations.length, funded, strategies.data]);

  const totalWeight = allocations.reduce((sum, item) => sum + item.weight_pct, 0);
  const strategiesList = strategies.data ?? [];

  const switchMode = (next: "single" | "portfolio"): void => {
    setMode(next);
    if (next === "portfolio" && allocations.length < 2) {
      const picks = funded.slice(0, 2);
      const keys = strategiesList.map((item) => item.key);
      setAllocations(
        picks.map((instrument, index) => ({
          instrument_id: instrument.id,
          strategy_key: keys[index % Math.max(keys.length, 1)] ?? "ema_cross",
          weight_pct: picks.length > 0 ? Math.floor(100 / picks.length) : 50,
        })),
      );
    }
  };

  const updateAllocation = (
    index: number,
    patch: Partial<BacktestAllocation>,
  ): void => {
    setAllocations((current) =>
      current.map((item, position) =>
        position === index ? { ...item, ...patch } : item,
      ),
    );
  };

  const comparison = useBacktestComparison(selected);
  const comparisonEquity = useComparisonEquity(selected);

  const handleRun = (): void => {
    setError(null);
    if (mode === "portfolio") {
      if (allocations.length < 2) {
        setError(t("backtests.form.portfolioMin"));
        return;
      }
      if (totalWeight > 100) {
        setError(t("backtests.form.portfolioWeight"));
        return;
      }
      const request: BacktestRequest = {
        strategy_key: "portfolio",
        instrument_ids: allocations.map((item) => item.instrument_id),
        allocations,
        timeframe,
        start: isoDate(periodDays),
        end: isoDate(0),
        initial_cash: initialCash,
        position_size_pct: 100,
        commission_bps: commission,
        spread_bps: spread,
        slippage_bps: slippage,
        max_holding_bars: 0,
        participation: 1,
        allow_shorts: allowShorts,
      };
      runBacktest.mutate(request, {
        onSuccess: (result) => {
          navigate(`/backtests/${result.run_id}`);
        },
        onError: (caught) => {
          setError(t("backtests.form.failed", { message: caught.message }));
        },
      });
      return;
    }
    if (instrumentId === null) {
      return;
    }
    const request: BacktestRequest = {
      strategy_key: strategyKey,
      instrument_ids: [instrumentId],
      timeframe,
      start: isoDate(periodDays),
      end: isoDate(0),
      initial_cash: initialCash,
      position_size_pct: 100,
      commission_bps: commission,
      spread_bps: spread,
      slippage_bps: slippage,
      max_holding_bars: 0,
      participation: 1,
      allow_shorts: allowShorts,
    };
    runBacktest.mutate(request, {
      onSuccess: (result) => {
        navigate(`/backtests/${result.run_id}`);
      },
      onError: (caught) => {
        setError(t("backtests.form.failed", { message: caught.message }));
      },
    });
  };

  const toggleSelected = (runId: number): void => {
    setSelected((current) => {
      if (current.includes(runId)) {
        return current.filter((id) => id !== runId);
      }
      return [...current, runId].slice(-2);
    });
  };

  return (
    <div className="flex flex-col gap-5">
      <div>
        <h1 className="text-2xl font-semibold text-white">{t("backtests.title")}</h1>
        <p className="text-sm text-mist-400">{t("backtests.subtitle")}</p>
      </div>

      <Card>
        <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
          <label className="flex flex-col gap-1 text-xs text-mist-400">
            {t("backtests.form.mode")}
            <select
              value={mode}
              onChange={(event) => {
                switchMode(event.target.value as "single" | "portfolio");
              }}
              className="rounded-md border border-ink-600 bg-ink-900 px-2 py-1.5 text-sm text-mist-200"
            >
              <option value="single">{t("backtests.form.mode.single")}</option>
              <option value="portfolio">{t("backtests.form.mode.portfolio")}</option>
            </select>
          </label>

          <label
            className={`flex flex-col gap-1 text-xs text-mist-400 ${
              mode === "portfolio" ? "hidden" : ""
            }`}
          >
            {t("backtests.form.strategy")}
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

          <label
            className={`flex flex-col gap-1 text-xs text-mist-400 ${
              mode === "portfolio" ? "hidden" : ""
            }`}
          >
            {t("backtests.form.instrument")}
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
            {t("backtests.form.timeframe")}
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
            {t("backtests.form.period")}
            <select
              value={periodDays}
              onChange={(event) => {
                setPeriodDays(Number(event.target.value));
              }}
              className="rounded-md border border-ink-600 bg-ink-900 px-2 py-1.5 text-sm text-mist-200"
            >
              {PERIODS.map((days) => (
                <option key={days} value={days}>
                  {t("backtests.form.days", { days })}
                </option>
              ))}
            </select>
          </label>

          <label className="flex flex-col gap-1 text-xs text-mist-400">
            {t("backtests.form.cash")}
            <input
              type="number"
              min={100}
              step={100}
              value={initialCash}
              onChange={(event) => {
                setInitialCash(Number(event.target.value));
              }}
              className="rounded-md border border-ink-600 bg-ink-900 px-2 py-1.5 text-sm text-mist-200"
            />
          </label>

          <label className="flex flex-col gap-1 text-xs text-mist-400">
            {t("backtests.form.commission")}
            <input
              type="number"
              min={0}
              step={0.5}
              value={commission}
              onChange={(event) => {
                setCommission(Number(event.target.value));
              }}
              className="rounded-md border border-ink-600 bg-ink-900 px-2 py-1.5 text-sm text-mist-200"
            />
          </label>

          <label className="flex flex-col gap-1 text-xs text-mist-400">
            {t("backtests.form.spread")}
            <input
              type="number"
              min={0}
              step={0.5}
              value={spread}
              onChange={(event) => {
                setSpread(Number(event.target.value));
              }}
              className="rounded-md border border-ink-600 bg-ink-900 px-2 py-1.5 text-sm text-mist-200"
            />
          </label>

          <label className="flex flex-col gap-1 text-xs text-mist-400">
            {t("backtests.form.slippage")}
            <input
              type="number"
              min={0}
              step={0.5}
              value={slippage}
              onChange={(event) => {
                setSlippage(Number(event.target.value));
              }}
              className="rounded-md border border-ink-600 bg-ink-900 px-2 py-1.5 text-sm text-mist-200"
            />
          </label>
        </div>

        {mode === "portfolio" && (
          <div className="mt-4 flex flex-col gap-2 rounded-lg border border-ink-700/70 bg-ink-900/40 p-3">
            <p className="text-xs text-mist-400">{t("backtests.form.portfolioHint")}</p>
            {allocations.map((allocation, index) => (
              <div key={index} className="grid gap-2 md:grid-cols-4">
                <label className="flex flex-col gap-1 text-[11px] text-mist-400">
                  {t("backtests.form.allocation.instrument")}
                  <select
                    className="rounded-md border border-ink-600 bg-ink-900 px-2 py-1.5 text-sm text-mist-200"
                    value={allocation.instrument_id}
                    onChange={(event) => {
                      updateAllocation(index, {
                        instrument_id: Number(event.target.value),
                      });
                    }}
                  >
                    {funded.map((instrument) => (
                      <option key={instrument.id} value={instrument.id}>
                        {instrument.symbol}
                      </option>
                    ))}
                  </select>
                </label>
                <label className="flex flex-col gap-1 text-[11px] text-mist-400">
                  {t("backtests.form.allocation.strategy")}
                  <select
                    className="rounded-md border border-ink-600 bg-ink-900 px-2 py-1.5 text-sm text-mist-200"
                    value={allocation.strategy_key}
                    onChange={(event) => {
                      updateAllocation(index, {
                        strategy_key: event.target.value,
                      });
                    }}
                  >
                    {strategiesList.map((strategy) => (
                      <option key={strategy.key} value={strategy.key}>
                        {strategy.name}
                      </option>
                    ))}
                  </select>
                </label>
                <label className="flex flex-col gap-1 text-[11px] text-mist-400">
                  {t("backtests.form.allocation.weight")}
                  <input
                    className="rounded-md border border-ink-600 bg-ink-900 px-2 py-1.5 text-sm text-mist-200"
                    type="number"
                    min={1}
                    max={100}
                    value={allocation.weight_pct}
                    onChange={(event) => {
                      updateAllocation(index, {
                        weight_pct: Number(event.target.value),
                      });
                    }}
                  />
                </label>
                <div className="flex items-end">
                  <Button
                    variant="ghost"
                    disabled={allocations.length <= 2}
                    onClick={() => {
                      setAllocations((current) =>
                        current.filter((_, position) => position !== index),
                      );
                    }}
                  >
                    {t("backtests.form.allocation.remove")}
                  </Button>
                </div>
              </div>
            ))}
            <div className="flex flex-wrap items-center gap-3">
              <Button
                variant="ghost"
                disabled={funded.length === 0 || allocations.length >= 8}
                onClick={() => {
                  const used = new Set(allocations.map((item) => item.instrument_id));
                  const next = funded.find((item) => !used.has(item.id)) ?? funded[0];
                  if (next !== undefined) {
                    setAllocations((current) => [
                      ...current,
                      {
                        instrument_id: next.id,
                        strategy_key: strategiesList[0]?.key ?? "ema_cross",
                        weight_pct: 10,
                      },
                    ]);
                  }
                }}
              >
                {t("backtests.form.allocation.add")}
              </Button>
              <span className="text-xs text-mist-400">
                {t("backtests.form.allocation.total", { total: totalWeight })}
              </span>
            </div>
          </div>
        )}

        <div className="mt-4 flex flex-wrap items-center gap-3">
          <label className="flex items-center gap-2 text-xs text-mist-400">
            <input
              type="checkbox"
              checked={allowShorts}
              onChange={(event) => {
                setAllowShorts(event.target.checked);
              }}
            />
            {t("backtests.form.shorts")}
          </label>
          <Button
            disabled={
              runBacktest.isPending ||
              (mode === "single"
                ? instrumentId === null
                : allocations.length < 2 || totalWeight > 100)
            }
            onClick={handleRun}
          >
            {runBacktest.isPending ? t("backtests.form.running") : t("backtests.form.run")}
          </Button>
          <span className="text-xs text-mist-400">{t("backtests.form.hint")}</span>
        </div>
        {error !== null && (
          <p role="alert" className="mt-3 text-sm text-rose-300">
            {error}
          </p>
        )}
      </Card>

      <Card className="overflow-x-auto p-0">
        {runs.isLoading && <p className="p-5 text-sm text-mist-400">{t("common.loading")}</p>}
        {runs.data !== undefined && runs.data.length === 0 && (
          <p className="p-5 text-sm text-mist-400">{t("backtests.list.empty")}</p>
        )}
        {runs.data !== undefined && runs.data.length > 0 && (
          <table className="w-full min-w-[980px] text-left text-sm">
            <thead className="border-b border-ink-700/70 text-[11px] uppercase tracking-wider text-mist-400">
              <tr>
                <th className="px-4 py-3 font-medium">{t("backtests.column.compare")}</th>
                <th className="px-4 py-3 font-medium">#</th>
                <th className="px-4 py-3 font-medium">{t("backtests.column.strategy")}</th>
                <th className="px-4 py-3 font-medium">{t("backtests.column.period")}</th>
                <th className="px-4 py-3 font-medium">{t("backtests.column.tf")}</th>
                <th className="px-4 py-3 font-medium">{t("backtests.column.return")}</th>
                <th className="px-4 py-3 font-medium">{t("backtests.column.dd")}</th>
                <th className="px-4 py-3 font-medium">{t("backtests.column.trades")}</th>
                <th className="px-4 py-3 font-medium">{t("backtests.column.status")}</th>
                <th className="px-4 py-3 text-right font-medium">{t("backtests.column.open")}</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-ink-700/60">
              {runs.data.map((run: BacktestListItem) => (
                <tr key={run.run_id} className="align-top">
                  <td className="px-4 py-3">
                    <input
                      type="checkbox"
                      checked={selected.includes(run.run_id)}
                      onChange={() => {
                        toggleSelected(run.run_id);
                      }}
                      aria-label={`compare ${run.run_id}`}
                    />
                  </td>
                  <td className="px-4 py-3 font-mono text-xs text-mist-400">{run.run_id}</td>
                  <td className="px-4 py-3 text-mist-200">{run.strategy_key ?? "—"}</td>
                  <td className="px-4 py-3 font-mono text-xs text-mist-400">
                    {run.period.start} — {run.period.end}
                  </td>
                  <td className="px-4 py-3 font-mono text-xs text-mist-400">
                    {run.timeframe ?? "—"}
                  </td>
                  <td
                    className={`px-4 py-3 font-mono text-xs ${
                      (run.metrics.total_return_pct ?? 0) >= 0 ? "text-emerald-300" : "text-rose-300"
                    }`}
                  >
                    {percent(run.metrics.total_return_pct)}
                  </td>
                  <td className="px-4 py-3 font-mono text-xs text-rose-300">
                    {percent(run.metrics.max_drawdown_pct)}
                  </td>
                  <td className="px-4 py-3 font-mono text-xs text-mist-200">
                    {run.metrics.trades ?? 0}
                  </td>
                  <td className="px-4 py-3">
                    <Badge tone={run.status === "done" ? "success" : run.status === "failed" ? "danger" : "warning"}>
                      {run.status}
                    </Badge>
                  </td>
                  <td className="px-4 py-3 text-right">
                    <Link
                      to={`/backtests/${run.run_id}`}
                      className="text-xs text-emerald-300 hover:text-emerald-200"
                    >
                      {t("backtests.column.open")}
                    </Link>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </Card>

      {comparison.data !== undefined && comparison.data.length >= 2 && (
        <Card>
          <h2 className="text-base font-semibold text-white">{t("backtests.compare.title")}</h2>
          <ComparisonEquityChart series={comparisonEquity.data ?? []} />
          <table className="mt-3 w-full text-left text-sm">
            <thead className="text-[11px] uppercase tracking-wider text-mist-400">
              <tr>
                <th className="py-2 pr-4 font-medium">{t("backtests.compare.metric")}</th>
                {comparison.data.map((item) => (
                  <th key={item.run_id} className="py-2 pr-4 font-mono font-medium">
                    #{item.run_id}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody className="divide-y divide-ink-700/60 text-mist-200">
              {[
                ["total_return_pct", t("backtests.metric.return")],
                ["max_drawdown_pct", t("backtests.metric.dd")],
                ["sharpe", t("backtests.metric.sharpe")],
                ["trades", t("backtests.metric.trades")],
                ["fees_paid", t("backtests.metric.fees")],
              ].map(([key, label]) => (
                <tr key={key}>
                  <td className="py-2 pr-4 text-mist-400">{label}</td>
                  {comparison.data?.map((item) => (
                    <td key={item.run_id} className="py-2 pr-4 font-mono text-xs">
                      {String(item.metrics[key] ?? "—")}
                    </td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        </Card>
      )}
    </div>
  );
}
