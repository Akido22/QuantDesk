import { useState } from "react";
import { Link } from "react-router-dom";

import type { InstrumentInfo, Timeframe } from "../api/market";
import { useI18n } from "../hooks/useI18n";
import { useInstruments, useSyncInstrument } from "../hooks/useMarket";
import { assetClassKey, formatPercent, formatTs } from "../lib/format";
import { Badge } from "../components/ui/Badge";
import type { BadgeTone } from "../components/ui/Badge";
import { Button } from "../components/ui/Button";
import { Card } from "../components/ui/Card";

const TABLE_TIMEFRAME: Timeframe = "1h";

interface Feedback {
  instrumentId: number;
  ok: boolean;
  text: string;
}

function sourceTone(instrument: InstrumentInfo, provider: string): BadgeTone {
  const source = instrument.sources.find((item) => item.provider === provider);
  if (source === undefined) {
    return "neutral";
  }
  if (!source.implemented) {
    return "warning";
  }
  return source.is_primary ? "info" : "neutral";
}

export function DataPage() {
  const { t } = useI18n();
  const instruments = useInstruments(TABLE_TIMEFRAME);
  const sync = useSyncInstrument();
  const [feedback, setFeedback] = useState<Feedback | null>(null);

  const handleSync = (instrument: InstrumentInfo): void => {
    setFeedback(null);
    sync.mutate(
      { instrumentId: instrument.id, timeframe: TABLE_TIMEFRAME },
      {
        onSuccess: (result) => {
          setFeedback({
            instrumentId: instrument.id,
            ok: true,
            text: t("data.syncDone", { rows: result.rows_written, provider: result.provider }),
          });
        },
        onError: (error) => {
          setFeedback({
            instrumentId: instrument.id,
            ok: false,
            text: t("data.syncFailed", { message: error.message }),
          });
        },
      },
    );
  };

  return (
    <div className="flex flex-col gap-5">
      <div>
        <h1 className="text-2xl font-semibold text-white">{t("data.title")}</h1>
        <p className="text-sm text-mist-400">{t("data.subtitle")}</p>
      </div>

      {feedback !== null && (
        <p
          role="status"
          className={`rounded-lg border px-3 py-2 text-sm ${
            feedback.ok
              ? "border-emerald-500/40 bg-emerald-500/10 text-emerald-300"
              : "border-rose-500/40 bg-rose-500/10 text-rose-300"
          }`}
        >
          {feedback.text}
        </p>
      )}

      <Card className="overflow-x-auto p-0">
        {instruments.isLoading && <p className="p-5 text-sm text-mist-400">{t("common.loading")}</p>}
        {instruments.isError && (
          <p className="p-5 text-sm text-rose-300">{instruments.error.message}</p>
        )}
        {instruments.data !== undefined && instruments.data.length === 0 && (
          <p className="p-5 text-sm text-mist-400">{t("data.empty")}</p>
        )}

        {instruments.data !== undefined && instruments.data.length > 0 && (
          <table className="w-full min-w-[900px] text-left text-sm">
            <thead className="border-b border-ink-700/70 text-[11px] uppercase tracking-wider text-mist-400">
              <tr>
                <th className="px-4 py-3 font-medium">{t("data.column.symbol")}</th>
                <th className="px-4 py-3 font-medium">{t("data.column.asset")}</th>
                <th className="px-4 py-3 font-medium">{t("data.column.sources")}</th>
                <th className="px-4 py-3 font-medium">{t("data.column.depth")}</th>
                <th className="px-4 py-3 font-medium">{t("data.column.missing")}</th>
                <th className="px-4 py-3 font-medium">{t("data.column.status")}</th>
                <th className="px-4 py-3 text-right font-medium">{t("data.chart")}</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-ink-700/60">
              {instruments.data.map((instrument) => {
                const assetKey = assetClassKey(instrument.asset_class);
                const pending = sync.isPending && sync.variables?.instrumentId === instrument.id;
                return (
                  <tr key={instrument.id} className="align-top">
                    <td className="px-4 py-3">
                      <Link
                        to={`/charts/${instrument.id}`}
                        className="font-mono text-sm text-mist-200 hover:text-emerald-300"
                      >
                        {instrument.symbol}
                      </Link>
                      <p className="mt-1 flex flex-wrap items-center gap-1">
                        {instrument.is_delayed && (
                          <Badge tone="warning">{t("badge.delayed")}</Badge>
                        )}
                        {instrument.source === null && (
                          <Badge tone="neutral">{t("badge.noData")}</Badge>
                        )}
                      </p>
                    </td>
                    <td className="px-4 py-3 text-mist-400">
                      {assetKey === null ? instrument.asset_class : t(assetKey)}
                    </td>
                    <td className="px-4 py-3">
                      <div className="flex flex-col gap-1">
                        {instrument.sources.map((source) => (
                          <span key={source.provider} className="flex items-center gap-1">
                            <Badge tone={sourceTone(instrument, source.provider)}>
                              {source.provider}
                            </Badge>
                            <span className="font-mono text-[11px] text-mist-400">
                              {source.provider_symbol}
                            </span>
                            {source.is_primary && (
                              <span className="text-[11px] text-mist-400">
                                · {t("data.primary")}
                              </span>
                            )}
                          </span>
                        ))}
                      </div>
                    </td>
                    <td className="px-4 py-3 font-mono text-xs text-mist-200">
                      {instrument.depth.bars === 0 ? (
                        <span className="text-mist-400">{t("data.noData")}</span>
                      ) : (
                        <>
                          <div>{t("data.bars", { count: instrument.depth.bars })}</div>
                          <div className="text-mist-400">
                            {formatTs(instrument.depth.first_ts)} — {formatTs(instrument.depth.last_ts)}
                          </div>
                        </>
                      )}
                    </td>
                    <td className="px-4 py-3 font-mono text-xs text-mist-200">
                      {formatPercent(instrument.missing_percent)}
                    </td>
                    <td className="px-4 py-3 text-xs text-mist-400">
                      {instrument.last_ingest === null
                        ? "—"
                        : t("data.lastIngest", { status: instrument.last_ingest.status })}
                      <div className="mt-1 font-mono text-mist-200">
                        {instrument.source ?? "—"}
                      </div>
                    </td>
                    <td className="px-4 py-3">
                      <div className="flex flex-col items-end gap-2">
                        <Link
                          to={`/charts/${instrument.id}`}
                          className="text-xs text-emerald-300 hover:text-emerald-200"
                        >
                          {t("data.chart")}
                        </Link>
                        <Button
                          variant="ghost"
                          disabled={pending}
                          onClick={() => {
                            handleSync(instrument);
                          }}
                        >
                          {pending === true ? t("data.syncing") : t("data.sync")}
                        </Button>
                      </div>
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
