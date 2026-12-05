import type { ComponentState, StatusReport } from "../api/types";
import { useI18n } from "../hooks/useI18n";
import type { Translate } from "../hooks/useI18n";
import type { WsConnectionState } from "../hooks/useStatusChannel";
import { Badge } from "./ui/Badge";
import type { BadgeTone } from "./ui/Badge";
import { Button } from "./ui/Button";
import { Card } from "./ui/Card";

interface StatusPanelProps {
  connection: WsConnectionState;
  report: StatusReport | undefined;
  isLoading: boolean;
  onRefresh: () => void;
}

type StateOrUnknown = ComponentState | "unknown";

function toneFor(state: StateOrUnknown): BadgeTone {
  if (state === "ok") {
    return "success";
  }
  if (state === "degraded") {
    return "warning";
  }
  if (state === "down") {
    return "danger";
  }
  return "neutral";
}

function labelFor(state: StateOrUnknown, t: Translate): string {
  return t(`status.${state}`);
}

function formatDuration(seconds: number): string {
  const total = Math.max(0, Math.floor(seconds));
  const hours = Math.floor(total / 3600);
  const minutes = Math.floor((total % 3600) / 60);
  const rest = total % 60;
  return [hours, minutes, rest].map((part) => String(part).padStart(2, "0")).join(":");
}

function formatUtc(iso: string | undefined, fallback: string): string {
  if (iso === undefined) {
    return fallback;
  }
  const time = new Date(iso);
  if (Number.isNaN(time.getTime())) {
    return fallback;
  }
  return `${time.toISOString().slice(11, 19)} UTC`;
}

export function StatusPanel({ connection, report, isLoading, onRefresh }: StatusPanelProps) {
  const { t } = useI18n();

  const components = new Map<string, ComponentState>();
  for (const component of report?.components ?? []) {
    components.set(component.name, component.status);
  }

  const databaseState: StateOrUnknown = components.get("database") ?? "unknown";
  const workerState: StateOrUnknown = components.get("worker") ?? "unknown";
  const apiState: StateOrUnknown = report === undefined ? "unknown" : "ok";
  const wsState: StateOrUnknown =
    connection === "open" ? "ok" : connection === "connecting" ? "degraded" : "down";

  const tiles: { key: string; label: string; state: StateOrUnknown }[] = [
    { key: "api", label: t("dashboard.status.api"), state: apiState },
    { key: "database", label: t("dashboard.status.database"), state: databaseState },
    { key: "worker", label: t("dashboard.status.worker"), state: workerState },
    { key: "websocket", label: t("dashboard.status.websocket"), state: wsState },
  ];

  const rows: { label: string; value: string }[] = [
    { label: t("dashboard.field.version"), value: report?.version ?? t("common.unknown") },
    { label: t("dashboard.field.environment"), value: report?.env ?? t("common.unknown") },
    { label: t("dashboard.field.schema"), value: report?.schema_version ?? t("common.unknown") },
    {
      label: t("dashboard.field.uptime"),
      value: report === undefined ? t("common.unknown") : formatDuration(report.uptime_seconds),
    },
    {
      label: t("dashboard.field.ready"),
      value: report === undefined ? t("common.unknown") : report.ready ? t("dashboard.ready.yes") : t("dashboard.ready.no"),
    },
    {
      label: t("dashboard.field.pending"),
      value:
        report === undefined
          ? t("common.unknown")
          : report.pending_migrations === 0
            ? t("dashboard.pending.none")
            : String(report.pending_migrations),
    },
    {
      label: t("dashboard.field.serverTime"),
      value: formatUtc(report?.server_time, t("common.unknown")),
    },
  ];

  return (
    <Card>
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h2 className="text-base font-semibold text-white">{t("dashboard.status.title")}</h2>
          <p className="text-xs text-mist-400">{t("dashboard.status.hint")}</p>
        </div>
        <div className="flex items-center gap-2">
          <Badge tone={toneFor(wsState)}>{t(`ws.${connection}`)}</Badge>
          <Badge tone={toneFor(report?.status ?? "unknown")}>
            {labelFor(report?.status ?? "unknown", t)}
          </Badge>
          <Button variant="ghost" onClick={onRefresh} disabled={isLoading}>
            {t("nav.refresh")}
          </Button>
        </div>
      </div>

      <div className="mt-5 grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
        {tiles.map((tile) => (
          <div key={tile.key} className="rounded-lg border border-ink-700/70 bg-ink-850 p-3">
            <p className="text-[11px] font-medium uppercase tracking-wide text-mist-400">
              {tile.label}
            </p>
            <div className="mt-2">
              <Badge tone={toneFor(tile.state)}>{labelFor(tile.state, t)}</Badge>
            </div>
          </div>
        ))}
      </div>

      <dl className="mt-5 grid gap-x-6 gap-y-2 border-t border-ink-700/70 pt-4 text-sm sm:grid-cols-2">
        {rows.map((row) => (
          <div key={row.label} className="flex items-baseline justify-between gap-4">
            <dt className="text-mist-400">{row.label}</dt>
            <dd className="font-mono text-mist-200">{row.value}</dd>
          </div>
        ))}
      </dl>
    </Card>
  );
}
