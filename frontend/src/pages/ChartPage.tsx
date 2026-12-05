import { useEffect, useMemo, useState } from "react";
import { Link, useParams } from "react-router-dom";

import type { IndicatorValue, Timeframe } from "../api/market";
import { PriceChart } from "../components/PriceChart";
import type { OverlaySeries } from "../components/PriceChart";
import { Badge } from "../components/ui/Badge";
import { Button } from "../components/ui/Button";
import { Card } from "../components/ui/Card";
import { useI18n } from "../hooks/useI18n";
import { useBars, useInstrument, useSyncInstrument } from "../hooks/useMarket";
import { assetClassKey, formatPercent, formatTs } from "../lib/format";

const MAIN_TIMEFRAMES: Timeframe[] = ["5m", "15m", "30m", "1h", "4h", "1d"];
const EMA_COLOR = "#38bdf8";
const BAND_COLOR = "#a78bfa";

function lineOf(value: IndicatorValue | undefined): (number | null)[] {
  return Array.isArray(value) ? value : [];
}

function bandOf(value: IndicatorValue | undefined): Record<string, (number | null)[]> {
  if (value === undefined || Array.isArray(value)) {
    return {};
  }
  return value;
}

export function ChartPage() {
  const { t } = useI18n();
  const params = useParams<{ instrumentId: string }>();
  const instrumentId = Number(params.instrumentId);
  const [timeframe, setTimeframe] = useState<Timeframe>("1h");
  const [feedback, setFeedback] = useState<string | null>(null);

  const instrumentQuery = useInstrument(instrumentId, timeframe);
  const barsQuery = useBars(instrumentId, timeframe);
  const sync = useSyncInstrument();

  const options = useMemo<Timeframe[]>(() => {
    const supported = instrumentQuery.data?.timeframes ?? [];
    const filtered = MAIN_TIMEFRAMES.filter((item) => supported.includes(item));
    return filtered.length > 0 ? filtered : [timeframe];
  }, [instrumentQuery.data, timeframe]);

  const optionKey = options.join("|");
  useEffect(() => {
    if (!options.includes(timeframe)) {
      setTimeframe(options[0]);
    }
  }, [optionKey, options, timeframe]);

  const data = barsQuery.data;
  const instrument = instrumentQuery.data;

  const overlays = useMemo<OverlaySeries[]>(() => {
    if (data === undefined) {
      return [];
    }
    const ema = lineOf(data.indicators["ema_20"]);
    const band = bandOf(data.indicators["bollinger_20_2"]);
    const result: OverlaySeries[] = [];
    if (ema.length > 0) {
      result.push({ key: "ema", color: EMA_COLOR, values: ema });
    }
    for (const [key, label] of [
      ["upper", "bb-upper"],
      ["middle", "bb-middle"],
      ["lower", "bb-lower"],
    ] as const) {
      const values = band[key] ?? [];
      if (values.length > 0) {
        result.push({
          key: label,
          color: key === "middle" ? "#64748b" : BAND_COLOR,
          values,
          dashed: key !== "middle",
        });
      }
    }
    return result;
  }, [data]);

  const rsi = useMemo(() => (data === undefined ? [] : lineOf(data.indicators["rsi_14"])), [data]);

  const handleSync = (): void => {
    setFeedback(null);
    sync.mutate(
      { instrumentId, timeframe },
      {
        onSuccess: (result) => {
          setFeedback(t("data.syncDone", { rows: result.rows_written, provider: result.provider }));
        },
        onError: (error) => {
          setFeedback(t("data.syncFailed", { message: error.message }));
        },
      },
    );
  };

  const assetKey = instrument === undefined ? null : assetClassKey(instrument.asset_class);
  const hasBars = data !== undefined && data.bars.length > 0;

  return (
    <div className="flex flex-col gap-5">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <Link to="/data" className="text-xs text-mist-400 hover:text-mist-200">
            ← {t("common.back")}
          </Link>
          <h1 className="mt-1 flex flex-wrap items-center gap-2 text-2xl font-semibold text-white">
            <span className="font-mono">{instrument?.symbol ?? `#${instrumentId}`}</span>
            {assetKey !== null && <Badge tone="neutral">{t(assetKey)}</Badge>}
            {data?.is_delayed === true && <Badge tone="warning">{t("badge.delayed")}</Badge>}
            {instrument?.sources.some((source) => !source.implemented) === true && (
              <Badge tone="warning">{t("badge.fallback")}</Badge>
            )}
          </h1>
          <p className="text-sm text-mist-400">{t("chart.title")}</p>
        </div>

        <div className="flex flex-col items-end gap-2">
          <div className="flex gap-1 rounded-lg border border-ink-700 bg-ink-900 p-0.5">
            {options.map((option) => (
              <button
                key={option}
                type="button"
                aria-pressed={option === timeframe}
                onClick={() => {
                  setTimeframe(option);
                  setFeedback(null);
                }}
                className={`rounded-md px-2.5 py-1 font-mono text-xs transition ${
                  option === timeframe
                    ? "bg-ink-700 text-white"
                    : "text-mist-400 hover:text-mist-200"
                }`}
              >
                {option}
              </button>
            ))}
          </div>
          <Button variant="ghost" disabled={sync.isPending} onClick={handleSync}>
            {sync.isPending ? t("data.syncing") : t("data.sync")}
          </Button>
        </div>
      </div>

      {feedback !== null && <p className="text-sm text-emerald-300">{feedback}</p>}

      {instrument !== undefined && (
        <div className="flex flex-wrap items-center gap-x-6 gap-y-1 rounded-lg border border-ink-700/70 bg-ink-900/60 px-4 py-3 text-xs text-mist-400">
          <span>
            {t("chart.source")}:{" "}
            <span className="font-mono text-mist-200">{data?.source ?? t("data.noData")}</span>
          </span>
          <span>
            {t("chart.depth")}:{" "}
            <span className="font-mono text-mist-200">
              {data === undefined ? "—" : String(data.depth.bars)}
            </span>
          </span>
          <span>
            {t("chart.missing")}:{" "}
            <span className="font-mono text-mist-200">
              {formatPercent(data?.missing_percent ?? instrument.missing_percent)}
            </span>
          </span>
          <span className="font-mono">
            {formatTs(instrument.depth.first_ts)} — {formatTs(instrument.depth.last_ts)}
          </span>
          {data?.volume_unit === "unavailable" && (
            <span className="text-amber-300">{t("chart.volumeUnavailable")}</span>
          )}
        </div>
      )}

      {barsQuery.isError && (
        <p className="text-sm text-rose-300">
          {t("chart.loadFailed", { message: barsQuery.error.message })}
        </p>
      )}

      {!hasBars && !barsQuery.isLoading && (
        <Card>
          <h2 className="text-base font-semibold text-white">{t("chart.empty.title")}</h2>
          <p className="mt-2 text-sm text-mist-400">{t("chart.empty.body")}</p>
        </Card>
      )}

      {hasBars && data !== undefined && (
        <Card className="p-3">
          <PriceChart bars={data.bars} overlays={overlays} rsi={rsi} />
          <div className="mt-2 flex flex-wrap items-center gap-4 px-1 text-[11px] text-mist-400">
            <span className="uppercase tracking-wider">{t("chart.indicators")}:</span>
            <span className="flex items-center gap-1">
              <span className="h-2 w-2 rounded-full" style={{ backgroundColor: EMA_COLOR }} />
              {t("chart.ema")}
            </span>
            <span className="flex items-center gap-1">
              <span className="h-2 w-2 rounded-full" style={{ backgroundColor: BAND_COLOR }} />
              {t("chart.bollinger")}
            </span>
            {rsi.length > 0 && (
              <span className="flex items-center gap-1">
                <span className="h-2 w-2 rounded-full bg-sky-400" />
                {t("chart.rsi")}
              </span>
            )}
          </div>
        </Card>
      )}
    </div>
  );
}
