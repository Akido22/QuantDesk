import { useEffect, useMemo, useState } from "react";

import type { Timeframe } from "../api/market";
import { Badge } from "../components/ui/Badge";
import { Button } from "../components/ui/Button";
import { Card } from "../components/ui/Card";
import { useI18n } from "../hooks/useI18n";
import {
  useActivateML,
  useDeleteML,
  useMLModel,
  useMLModels,
  usePruneML,
  useTrainML,
  useWalkForwardML,
} from "../hooks/useML";
import { useInstruments } from "../hooks/useMarket";

const TIMEFRAMES: Timeframe[] = ["1h", "4h", "1d"];

function metric(value: number | undefined): string {
  return value === undefined ? "—" : value.toFixed(3);
}

export function MLPage() {
  const { t } = useI18n();
  const instruments = useInstruments("1h");

  const [instrumentId, setInstrumentId] = useState<number | null>(null);
  const [timeframe, setTimeframe] = useState<Timeframe>("1h");
  const [horizon, setHorizon] = useState(5);
  const [threshold, setThreshold] = useState(0.55);
  const [windows, setWindows] = useState(5);
  const model = useMLModel(instrumentId ?? undefined, timeframe);
  const models = useMLModels();
  const train = useTrainML();
  const activateModel = useActivateML();
  const deleteModel = useDeleteML();
  const pruneModels = usePruneML();
  const walkForward = useWalkForwardML();

  const funded = useMemo(
    () => (instruments.data ?? []).filter((item) => item.depth.bars >= 120),
    [instruments.data],
  );

  useEffect(() => {
    if (instrumentId === null && funded.length > 0) {
      setInstrumentId(funded[0].id);
    }
  }, [funded, instrumentId]);

  const metadata = model.data?.metadata;
  const metrics = metadata?.metrics;

  const handleTrain = (): void => {
    if (instrumentId === null) {
      return;
    }
    train.mutate({ instrument_id: instrumentId, timeframe, horizon, threshold });
  };

  return (
    <div className="flex flex-col gap-5">
      <div>
        <h1 className="text-2xl font-semibold text-white">{t("ml.title")}</h1>
        <p className="text-sm text-mist-400">{t("ml.subtitle")}</p>
      </div>

      <Card>
        <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
          <label className="flex flex-col gap-1 text-xs text-mist-400">
            {t("ml.form.instrument")}
            <select
              className="rounded-md border border-ink-600 bg-ink-900 px-2 py-1.5 text-sm text-mist-200"
              value={instrumentId ?? ""}
              onChange={(event) => {
                setInstrumentId(Number(event.target.value));
              }}
            >
              {funded.map((instrument) => (
                <option key={instrument.id} value={instrument.id}>
                  {instrument.symbol} ({instrument.depth.bars})
                </option>
              ))}
            </select>
          </label>
          <label className="flex flex-col gap-1 text-xs text-mist-400">
            {t("ml.form.timeframe")}
            <select
              className="rounded-md border border-ink-600 bg-ink-900 px-2 py-1.5 text-sm text-mist-200"
              value={timeframe}
              onChange={(event) => {
                setTimeframe(event.target.value as Timeframe);
              }}
            >
              {TIMEFRAMES.map((item) => (
                <option key={item} value={item}>
                  {item}
                </option>
              ))}
            </select>
          </label>
          <label className="flex flex-col gap-1 text-xs text-mist-400">
            {t("ml.form.horizon")}
            <input
              className="rounded-md border border-ink-600 bg-ink-900 px-2 py-1.5 text-sm text-mist-200"
              type="number"
              min={1}
              max={100}
              value={horizon}
              onChange={(event) => {
                setHorizon(Number(event.target.value));
              }}
            />
          </label>
          <label className="flex flex-col gap-1 text-xs text-mist-400">
            {t("ml.form.threshold")}
            <input
              className="rounded-md border border-ink-600 bg-ink-900 px-2 py-1.5 text-sm text-mist-200"
              type="number"
              min={0.51}
              max={0.99}
              step={0.01}
              value={threshold}
              onChange={(event) => {
                setThreshold(Number(event.target.value));
              }}
            />
          </label>
        </div>
        <div className="mt-4 flex flex-wrap items-center gap-3">
          <Button disabled={train.isPending || instrumentId === null} onClick={handleTrain}>
            {train.isPending ? t("ml.form.training") : t("ml.form.train")}
          </Button>
          <span className="text-xs text-mist-400">{t("ml.form.hint")}</span>
        </div>
        {train.isError && (
          <p role="alert" className="mt-3 text-sm text-rose-300">
            {t("ml.form.failed", { message: train.error.message })}
          </p>
        )}
        {train.isSuccess && (
          <p role="status" className="mt-3 text-sm text-emerald-300">
            {t("ml.form.success", {
              symbol: train.data.instrument.symbol,
              rows: train.data.rows,
            })}
          </p>
        )}
      </Card>

      <Card>
        <div className="flex flex-wrap items-center justify-between gap-3">
          <h2 className="text-sm font-semibold text-white">{t("ml.model.title")}</h2>
          <Badge tone={model.data?.trained ? "success" : "warning"}>
            {model.data?.trained ? t("ml.model.trained") : t("ml.model.missing")}
          </Badge>
        </div>

        {model.isLoading && <p className="mt-3 text-sm text-mist-400">{t("common.loading")}</p>}
        {!model.isLoading && !model.data?.trained && (
          <p className="mt-3 text-sm text-mist-400">{t("ml.model.empty")}</p>
        )}
        {model.data?.trained && (
          <div className="mt-4 flex flex-col gap-3">
            <dl className="grid gap-3 text-sm sm:grid-cols-2 lg:grid-cols-4">
              <div>
                <dt className="text-xs text-mist-400">{t("ml.model.symbol")}</dt>
                <dd className="text-mist-200">{metadata?.symbol ?? "—"}</dd>
              </div>
              <div>
                <dt className="text-xs text-mist-400">{t("ml.model.timeframe")}</dt>
                <dd className="text-mist-200">{metadata?.timeframe ?? "—"}</dd>
              </div>
              <div>
                <dt className="text-xs text-mist-400">{t("ml.model.horizon")}</dt>
                <dd className="text-mist-200">{metadata?.horizon ?? "—"}</dd>
              </div>
              <div>
                <dt className="text-xs text-mist-400">{t("ml.model.rows")}</dt>
                <dd className="text-mist-200">{metadata?.rows ?? "—"}</dd>
              </div>
              <div>
                <dt className="text-xs text-mist-400">{t("ml.model.accuracy")}</dt>
                <dd className="text-mist-200">{metric(metrics?.accuracy)}</dd>
              </div>
              <div>
                <dt className="text-xs text-mist-400">{t("ml.model.precision")}</dt>
                <dd className="text-mist-200">{metric(metrics?.precision)}</dd>
              </div>
              <div>
                <dt className="text-xs text-mist-400">{t("ml.model.recall")}</dt>
                <dd className="text-mist-200">{metric(metrics?.recall)}</dd>
              </div>
              <div>
                <dt className="text-xs text-mist-400">{t("ml.model.trainedAt")}</dt>
                <dd className="text-mist-200">
                  {metadata?.trained_at
                    ? new Date(metadata.trained_at).toLocaleString()
                    : "—"}
                </dd>
              </div>
            </dl>
            <p className="break-all text-xs text-mist-400">
              {t("ml.model.path")}: {model.data.model_path}
            </p>
          </div>
        )}
      </Card>

      <Card>
        <div className="flex flex-wrap items-center justify-between gap-3">
          <h2 className="text-sm font-semibold text-white">{t("ml.walkForward.title")}</h2>
          <span className="text-xs text-mist-400">{t("ml.walkForward.hint")}</span>
        </div>
        <div className="mt-3 flex flex-wrap items-end gap-3">
          <label className="flex flex-col gap-1 text-xs text-mist-400">
            {t("ml.walkForward.windows")}
            <input
              className="w-24 rounded-md border border-ink-600 bg-ink-900 px-2 py-1.5 text-sm text-mist-200"
              type="number"
              min={2}
              max={20}
              value={windows}
              onChange={(event) => {
                setWindows(Number(event.target.value));
              }}
            />
          </label>
          <Button
            disabled={walkForward.isPending || instrumentId === null}
            onClick={() => {
              if (instrumentId !== null) {
                walkForward.mutate({
                  instrument_id: instrumentId,
                  timeframe,
                  horizon,
                  windows,
                  threshold,
                });
              }
            }}
          >
            {walkForward.isPending ? t("ml.walkForward.running") : t("ml.walkForward.run")}
          </Button>
        </div>
        {walkForward.isError && (
          <p role="alert" className="mt-3 text-sm text-rose-300">
            {t("ml.walkForward.failed", { message: walkForward.error.message })}
          </p>
        )}
        {walkForward.isSuccess && (
          <div className="mt-4">
            <p className="text-sm text-mist-200">
              {t("ml.walkForward.aggregate", {
                accuracy: metric(walkForward.data.aggregate.accuracy),
                precision: metric(walkForward.data.aggregate.precision),
                recall: metric(walkForward.data.aggregate.recall),
              })}
            </p>
            <div className="mt-2 overflow-x-auto">
              <table className="w-full text-left text-sm">
                <thead className="text-xs uppercase tracking-wide text-mist-400">
                  <tr>
                    <th className="py-2 pr-3">{t("ml.walkForward.fold")}</th>
                    <th className="py-2 pr-3">{t("ml.walkForward.train")}</th>
                    <th className="py-2 pr-3">{t("ml.walkForward.test")}</th>
                    <th className="py-2 pr-3">Accuracy</th>
                    <th className="py-2 pr-3">Precision</th>
                    <th className="py-2">Recall</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-ink-700/60">
                  {walkForward.data.folds.map((fold) => (
                    <tr key={fold.fold} className="text-mist-200">
                      <td className="py-2 pr-3">{fold.fold}</td>
                      <td className="py-2 pr-3">{fold.train_rows}</td>
                      <td className="py-2 pr-3">{fold.test_rows}</td>
                      <td className="py-2 pr-3">{metric(fold.metrics.accuracy)}</td>
                      <td className="py-2 pr-3">{metric(fold.metrics.precision)}</td>
                      <td className="py-2">{metric(fold.metrics.recall)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
        )}
      </Card>
      <Card>
        <div className="flex flex-wrap items-center justify-between gap-3">
          <h2 className="text-sm font-semibold text-white">{t("ml.registry.title")}</h2>
          <div className="flex items-center gap-2">
            <span className="text-xs text-mist-400">
              {t("ml.registry.count", { count: models.data?.length ?? 0 })}
            </span>
            <Button
              variant="ghost"
              disabled={pruneModels.isPending || (models.data?.length ?? 0) === 0}
              onClick={() => {
                if (window.confirm(t("ml.registry.pruneConfirm"))) {
                  pruneModels.mutate(5);
                }
              }}
            >
              {pruneModels.isPending ? t("ml.registry.pruning") : t("ml.registry.prune")}
            </Button>
          </div>
        </div>
        {models.isLoading && <p className="mt-3 text-sm text-mist-400">{t("common.loading")}</p>}
        {!models.isLoading && (models.data?.length ?? 0) === 0 && (
          <p className="mt-3 text-sm text-mist-400">{t("ml.registry.empty")}</p>
        )}
        {(models.data?.length ?? 0) > 0 && (
          <div className="mt-3 overflow-x-auto">
            <table className="w-full text-left text-sm">
              <thead className="text-xs uppercase tracking-wide text-mist-400">
                <tr>
                  <th className="py-2 pr-3">{t("ml.registry.symbol")}</th>
                  <th className="py-2 pr-3">{t("ml.registry.timeframe")}</th>
                  <th className="py-2 pr-3">{t("ml.registry.horizon")}</th>
                  <th className="py-2 pr-3">{t("ml.registry.rows")}</th>
                  <th className="py-2 pr-3">{t("ml.registry.accuracy")}</th>
                  <th className="py-2 pr-3">{t("ml.registry.created")}</th>
                  <th className="py-2 pr-3">{t("ml.registry.status")}</th>
                  <th className="py-2" />
                </tr>
              </thead>
              <tbody className="divide-y divide-ink-700/60">
                {models.data?.map((record) => (
                  <tr key={record.id} className="text-mist-200">
                    <td className="py-2 pr-3">{record.symbol}</td>
                    <td className="py-2 pr-3">{record.timeframe}</td>
                    <td className="py-2 pr-3">{record.horizon}</td>
                    <td className="py-2 pr-3">{record.rows}</td>
                    <td className="py-2 pr-3">{metric(record.metrics.accuracy)}</td>
                    <td className="py-2 pr-3">
                      {new Date(record.created_at).toLocaleString()}
                    </td>
                    <td className="py-2 pr-3">
                      <Badge tone={record.is_active ? "success" : "neutral"}>
                        {record.is_active ? t("ml.registry.active") : t("ml.registry.inactive")}
                      </Badge>
                    </td>
                    <td className="py-2 text-right">
                      <div className="flex justify-end gap-1">
                        <Button
                          variant="ghost"
                          disabled={record.is_active || activateModel.isPending}
                          onClick={() => {
                            activateModel.mutate(record.id);
                          }}
                        >
                          {record.is_active
                            ? t("ml.registry.selected")
                            : t("ml.registry.activate")}
                        </Button>
                        <Button
                          variant="ghost"
                          disabled={deleteModel.isPending}
                          onClick={() => {
                            if (window.confirm(t("ml.registry.deleteConfirm"))) {
                              deleteModel.mutate(record.id);
                            }
                          }}
                        >
                          {t("ml.registry.delete")}
                        </Button>
                      </div>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
        {activateModel.isError && (
          <p role="alert" className="mt-3 text-sm text-rose-300">
            {t("ml.registry.failed", { message: activateModel.error.message })}
          </p>
        )}
        {pruneModels.isError && (
          <p role="alert" className="mt-3 text-sm text-rose-300">
            {t("ml.registry.pruneFailed", { message: pruneModels.error.message })}
          </p>
        )}
        {pruneModels.isSuccess && (
          <p role="status" className="mt-3 text-sm text-emerald-300">
            {t("ml.registry.pruned", { count: pruneModels.data.count })}
          </p>
        )}
      </Card>
    </div>
  );
}
