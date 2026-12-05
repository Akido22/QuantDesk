import { useState } from "react";

import type { SignalInfo } from "../api/signals";
import { Badge } from "../components/ui/Badge";
import type { BadgeTone } from "../components/ui/Badge";
import { Button } from "../components/ui/Button";
import { Card } from "../components/ui/Card";
import { useI18n } from "../hooks/useI18n";
import {
  useAcknowledgeSignal,
  useNotificationStatus,
  useRunScreener,
  useSignals,
  useStrategies,
} from "../hooks/useSignals";
import { formatTs } from "../lib/format";

const STATUSES = ["", "new", "acknowledged", "expired"] as const;
const TIMEFRAME = "1h" as const;

function statusTone(status: string): BadgeTone {
  if (status === "new") {
    return "info";
  }
  if (status === "acknowledged") {
    return "success";
  }
  if (status === "expired") {
    return "warning";
  }
  return "neutral";
}

function sideTone(side: string): BadgeTone {
  return side === "buy" ? "success" : "danger";
}

function price(value: number | null): string {
  return value === null ? "—" : value.toFixed(4);
}

export function SignalsPage() {
  const { t } = useI18n();
  const [statusFilter, setStatusFilter] = useState<string>("");
  const [strategyKey, setStrategyKey] = useState<string>("");
  const [summary, setSummary] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const strategies = useStrategies();
  const selected = strategies.data?.find((item) => item.key === strategyKey);
  const signals = useSignals({ status: statusFilter, strategyId: selected?.id });
  const notification = useNotificationStatus();
  const runScreener = useRunScreener();
  const acknowledge = useAcknowledgeSignal();

  const handleRun = (): void => {
    setError(null);
    setSummary(null);
    runScreener.mutate(
      { timeframe: TIMEFRAME, strategies: strategyKey === "" ? null : [strategyKey] },
      {
        onSuccess: (result) => {
          setSummary(
            t("signals.runDone", {
              instruments: result.instruments_scanned,
              strategies: result.strategies_run,
              signals: result.signals_created,
              seconds: (result.duration_ms / 1000).toFixed(2),
              channel: result.notification_channel,
            }),
          );
        },
        onError: (caught) => {
          setError(t("signals.runFailed", { message: caught.message }));
        },
      },
    );
  };

  const handleAcknowledge = (signal: SignalInfo): void => {
    acknowledge.mutate(signal.id, {
      onError: (caught) => {
        setError(t("signals.runFailed", { message: caught.message }));
      },
    });
  };

  return (
    <div className="flex flex-col gap-5">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h1 className="text-2xl font-semibold text-white">{t("signals.title")}</h1>
          <p className="text-sm text-mist-400">{t("signals.subtitle")}</p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <Badge tone={notification.data?.channel === "telegram" ? "success" : "warning"}>
            {t("signals.channel", {
              channel: notification.data?.channel ?? "…",
            })}
          </Badge>
          <Button disabled={runScreener.isPending} onClick={handleRun}>
            {runScreener.isPending ? t("signals.running") : t("signals.run")}
          </Button>
        </div>
      </div>

      {summary !== null && (
        <p
          role="status"
          className="rounded-lg border border-emerald-500/40 bg-emerald-500/10 px-3 py-2 text-sm text-emerald-300"
        >
          {summary}
        </p>
      )}
      {error !== null && (
        <p
          role="alert"
          className="rounded-lg border border-rose-500/40 bg-rose-500/10 px-3 py-2 text-sm text-rose-300"
        >
          {error}
        </p>
      )}

      <div className="flex flex-wrap items-center gap-3 text-xs text-mist-400">
        <label className="flex items-center gap-2">
          {t("signals.filter.status")}
          <select
            value={statusFilter}
            onChange={(event) => {
              setStatusFilter(event.target.value);
            }}
            className="rounded-md border border-ink-600 bg-ink-900 px-2 py-1 text-mist-200"
          >
            {STATUSES.map((status) => (
              <option key={status} value={status}>
                {status === "" ? t("signals.filter.all") : status}
              </option>
            ))}
          </select>
        </label>
        <label className="flex items-center gap-2">
          {t("signals.filter.strategy")}
          <select
            value={strategyKey}
            onChange={(event) => {
              setStrategyKey(event.target.value);
            }}
            className="rounded-md border border-ink-600 bg-ink-900 px-2 py-1 text-mist-200"
          >
            <option value="">{t("signals.filter.all")}</option>
            {(strategies.data ?? []).map((strategy) => (
              <option key={strategy.key} value={strategy.key}>
                {strategy.name}
              </option>
            ))}
          </select>
        </label>
        <span>
          {t("signals.found", { count: signals.data?.length ?? 0 })}
        </span>
      </div>

      <Card className="overflow-x-auto p-0">
        {signals.isLoading && <p className="p-5 text-sm text-mist-400">{t("common.loading")}</p>}
        {signals.isError && <p className="p-5 text-sm text-rose-300">{signals.error.message}</p>}
        {signals.data !== undefined && signals.data.length === 0 && (
          <p className="p-5 text-sm text-mist-400">{t("signals.empty")}</p>
        )}

        {signals.data !== undefined && signals.data.length > 0 && (
          <table className="w-full min-w-[1000px] text-left text-sm">
            <thead className="border-b border-ink-700/70 text-[11px] uppercase tracking-wider text-mist-400">
              <tr>
                <th className="px-4 py-3 font-medium">{t("signals.column.time")}</th>
                <th className="px-4 py-3 font-medium">{t("signals.column.instrument")}</th>
                <th className="px-4 py-3 font-medium">{t("signals.column.strategy")}</th>
                <th className="px-4 py-3 font-medium">{t("signals.column.side")}</th>
                <th className="px-4 py-3 font-medium">{t("signals.column.levels")}</th>
                <th className="px-4 py-3 font-medium">{t("signals.column.confidence")}</th>
                <th className="px-4 py-3 font-medium">{t("signals.column.reasons")}</th>
                <th className="px-4 py-3 font-medium">{t("signals.column.status")}</th>
                <th className="px-4 py-3 text-right font-medium">{t("signals.column.actions")}</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-ink-700/60">
              {signals.data.map((signal) => (
                <tr key={signal.id} className="align-top">
                  <td className="px-4 py-3 font-mono text-xs text-mist-400">
                    {formatTs(signal.created_at)}
                  </td>
                  <td className="px-4 py-3">
                    <span className="font-mono text-mist-200">{signal.symbol}</span>
                    <span className="ml-2 text-[11px] text-mist-400">{signal.timeframe}</span>
                  </td>
                  <td className="px-4 py-3 text-mist-200">{signal.strategy_name}</td>
                  <td className="px-4 py-3">
                    <Badge tone={sideTone(signal.side)}>{signal.side}</Badge>
                  </td>
                  <td className="px-4 py-3 font-mono text-xs text-mist-200">
                    <div>{t("signals.entry")} {price(signal.entry)}</div>
                    <div className="text-rose-300">
                      {t("signals.stop")} {price(signal.stop)}
                    </div>
                    <div className="text-emerald-300">
                      {t("signals.take")} {price(signal.take)}
                    </div>
                  </td>
                  <td className="px-4 py-3">
                    <div className="flex items-center gap-2">
                      <span className="font-mono text-xs text-mist-200">
                        {signal.confidence.toFixed(2)}
                      </span>
                      <span className="h-1.5 w-16 overflow-hidden rounded-full bg-ink-700">
                        <span
                          className="block h-full rounded-full bg-emerald-500"
                          style={{ width: `${Math.round(signal.confidence * 100)}%` }}
                        />
                      </span>
                    </div>
                  </td>
                  <td className="max-w-[320px] px-4 py-3 text-xs text-mist-400">
                    <ul className="flex list-inside list-disc flex-col gap-0.5">
                      {signal.reasons.map((reason) => (
                        <li key={reason}>{reason}</li>
                      ))}
                    </ul>
                  </td>
                  <td className="px-4 py-3">
                    <Badge tone={statusTone(signal.status)}>{signal.status}</Badge>
                  </td>
                  <td className="px-4 py-3 text-right">
                    {signal.status === "new" && (
                      <Button
                        variant="ghost"
                        disabled={acknowledge.isPending}
                        onClick={() => {
                          handleAcknowledge(signal);
                        }}
                      >
                        {t("signals.acknowledge")}
                      </Button>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </Card>

      <p className="text-xs leading-relaxed text-mist-400">
        {t("signals.stubNote", { channel: notification.data?.channel ?? "stub" })}
      </p>
    </div>
  );
}
