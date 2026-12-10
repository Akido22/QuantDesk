import { useState } from "react";

import type { LiveOrderRequest } from "../api/live";
import { Badge } from "../components/ui/Badge";
import { Button } from "../components/ui/Button";
import { Card } from "../components/ui/Card";
import { useAuth } from "../hooks/useAuth";
import { useI18n } from "../hooks/useI18n";
import {
  useArmLive,
  useDisableLive,
  useEnableLive,
  useKillSwitch,
  useLiveBalance,
  useLiveOrders,
  useLivePositions,
  useLiveReadiness,
  useLiveStatus,
  usePlaceLiveOrder,
  usePreflight,
  useReconcileLive,
} from "../hooks/useLive";

function money(value: number | undefined): string {
  return value === undefined ? "—" : value.toFixed(2);
}

export function LivePage() {
  const { t } = useI18n();
  const { user } = useAuth();
  const status = useLiveStatus();
  const readiness = useLiveReadiness();
  const brokerReady = status.data?.broker_configured === true && status.data?.master_enabled === true;
  const balance = useLiveBalance(brokerReady);
  const positions = useLivePositions(brokerReady);
  const orders = useLiveOrders(brokerReady);
  const preflight = usePreflight();
  const arm = useArmLive();
  const enable = useEnableLive();
  const disable = useDisableLive();
  const kill = useKillSwitch();
  const reconcile = useReconcileLive();
  const place = usePlaceLiveOrder();

  const [preflightResult, setPreflightResult] = useState<
    { nonce: string; checks: { name: string; ok: boolean }[] } | null
  >(null);
  const [armToken, setArmToken] = useState<string | null>(null);
  const [phrase, setPhrase] = useState("");
  const [form, setForm] = useState<LiveOrderRequest>({
    symbol: "BTCUSDT",
    side: "buy",
    qty: 0.001,
    order_type: "limit",
    price: 1000,
  });
  const [error, setError] = useState<string | null>(null);

  const data = status.data;
  const enabled = data?.enabled === true;
  const isAdmin = user?.role === "admin";

  const runPreflight = (): void => {
    setError(null);
    preflight.mutate(undefined, {
      onSuccess: (result) => {
        setPreflightResult({ nonce: result.nonce, checks: result.checks });
        setArmToken(null);
      },
      onError: (caught) => {
        setError(caught.message);
      },
    });
  };

  const runArm = (): void => {
    if (preflightResult === null) {
      return;
    }
    setError(null);
    arm.mutate(preflightResult.nonce, {
      onSuccess: (result) => {
        setArmToken(result.token);
      },
      onError: (caught) => {
        setError(caught.message);
      },
    });
  };

  const runEnable = (): void => {
    if (armToken === null) {
      return;
    }
    setError(null);
    enable.mutate(
      { token: armToken, confirm: phrase },
      {
        onSuccess: () => {
          setArmToken(null);
          setPreflightResult(null);
          setPhrase("");
        },
        onError: (caught) => {
          setError(caught.message);
        },
      },
    );
  };

  const submitOrder = (): void => {
    setError(null);
    place.mutate(form, {
      onError: (caught) => {
        setError(caught.message);
      },
    });
  };

  return (
    <div className="flex flex-col gap-5">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h1 className="flex flex-wrap items-center gap-2 text-2xl font-semibold text-white">
            {t("live.title")}
            <Badge tone={enabled ? "danger" : "info"}>live</Badge>
            {data !== undefined && <Badge tone="neutral">{data.environment}</Badge>}
            {data !== undefined && !data.broker_healthy && (
              <Badge tone="warning">degraded</Badge>
            )}
          </h1>
          <p className="text-sm text-mist-400">{t("live.subtitle")}</p>
        </div>
        {enabled && isAdmin && (
          <div className="flex gap-2">
            <Button
              variant="ghost"
              disabled={reconcile.isPending}
              onClick={() => {
                reconcile.mutate();
              }}
            >
              {t("live.reconcile")}
            </Button>
            <Button
              variant="ghost"
              disabled={kill.isPending}
              onClick={() => {
                kill.mutate(true);
              }}
            >
              {t("live.killSwitch")}
            </Button>
            <Button
              variant="ghost"
              disabled={disable.isPending}
              onClick={() => {
                disable.mutate();
              }}
            >
              {t("live.disable")}
            </Button>
          </div>
        )}
      </div>

      {data !== undefined && (
        <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-5">
          {[
            { label: t("live.master"), value: data.master_enabled ? t("common.yes") : t("common.no") },
            { label: t("live.enabled"), value: data.enabled ? t("common.yes") : t("common.no") },
            { label: t("live.broker"), value: data.broker ?? "—" },
            {
              label: t("live.health"),
              value: data.broker_healthy ? t("live.ok") : t("live.down"),
            },
            {
              label: t("live.equity"),
              value:
                data.balance === null
                  ? "—"
                  : `${money(data.balance.equity)} ${data.balance.currency}`,
            },
          ].map((card) => (
            <div key={card.label} className="rounded-lg border border-ink-700/70 bg-ink-900/70 p-3">
              <p className="text-[11px] uppercase tracking-wide text-mist-400">{card.label}</p>
              <p className="mt-1 font-mono text-lg text-white">{card.value}</p>
            </div>
          ))}
        </div>
      )}

      {error !== null && (
        <p role="alert" className="rounded-md border border-rose-700/50 bg-rose-950/30 p-3 text-sm text-rose-200">
          {error}
        </p>
      )}

      <Card>
        <div className="flex flex-wrap items-center justify-between gap-3">
          <h2 className="text-sm font-semibold text-white">{t("live.readiness.title")}</h2>
          <Badge tone={readiness.data?.ready ? "success" : "warning"}>
            {readiness.data?.ready
              ? t("live.readiness.ready")
              : t("live.readiness.notReady")}
          </Badge>
        </div>
        {readiness.isLoading && (
          <p className="mt-3 text-sm text-mist-400">{t("common.loading")}</p>
        )}
        {readiness.isError && (
          <p role="alert" className="mt-3 text-sm text-rose-300">
            {t("live.readiness.failed", { message: readiness.error.message })}
          </p>
        )}
        {readiness.data && (
          <div className="mt-3 flex flex-col gap-2">
            {readiness.data.checks.map((check) => (
              <div
                key={check.id}
                className="flex flex-wrap items-start justify-between gap-2 rounded-md border border-ink-700/60 px-3 py-2 text-sm"
              >
                <div>
                  <p className="text-mist-200">
                    {check.ok ? "✓" : "✗"} {check.id}
                  </p>
                  <p className="text-xs text-mist-400">{check.detail}</p>
                </div>
                <Badge tone={check.ok ? "success" : check.severity === "blocker" ? "danger" : "warning"}>
                  {check.severity}
                </Badge>
              </div>
            ))}
            {readiness.data.blockers.length > 0 && (
              <p className="text-xs text-rose-300">
                {t("live.readiness.blockers")}: {readiness.data.blockers.join(", ")}
              </p>
            )}
            {readiness.data.warnings.length > 0 && (
              <p className="text-xs text-amber-300">
                {t("live.readiness.warnings")}: {readiness.data.warnings.join(", ")}
              </p>
            )}
          </div>
        )}
      </Card>

      {data !== undefined && !data.master_enabled && (
        <Card>
          <p className="text-sm text-amber-300">{t("live.masterOff")}</p>
        </Card>
      )}

      {data !== undefined && data.master_enabled && !data.broker_configured && (
        <Card>
          <p className="text-sm text-amber-300">{t("live.noBroker")}</p>
        </Card>
      )}

      {data !== undefined && data.master_enabled && data.broker_configured && !enabled && (
        <Card>
          <h2 className="text-base font-semibold text-white">{t("live.enableTitle")}</h2>
          <p className="mt-1 text-xs text-mist-400">{t("live.enableHint")}</p>
          <div className="mt-3 flex flex-col gap-3">
            <div className="flex flex-wrap items-center gap-2">
              <Button disabled={preflight.isPending} onClick={runPreflight}>
                {t("live.step1")}
              </Button>
              {preflightResult !== null && (
                <span className="font-mono text-[11px] text-mist-400">
                  {preflightResult.checks.map((check) => `${check.name}:${check.ok ? "ok" : "fail"}`).join(" · ")}
                </span>
              )}
            </div>
            {preflightResult !== null && (
              <div className="flex flex-wrap items-center gap-2">
                <Button disabled={arm.isPending} onClick={runArm}>
                  {t("live.step2")}
                </Button>
                {armToken !== null && (
                  <span className="font-mono text-[11px] text-mist-400">
                    {t("live.tokenReady")}
                  </span>
                )}
              </div>
            )}
            {armToken !== null && (
              <div className="flex flex-wrap items-end gap-2">
                <label className="flex flex-col gap-1 text-xs text-mist-400">
                  {t("live.phrase")}
                  <input
                    value={phrase}
                    onChange={(event) => {
                      setPhrase(event.target.value);
                    }}
                    placeholder={data.confirm_phrase}
                    className="w-64 rounded-md border border-ink-600 bg-ink-900 px-2 py-1.5 text-sm text-mist-200"
                  />
                </label>
                <Button
                  disabled={enable.isPending || phrase !== data.confirm_phrase}
                  onClick={runEnable}
                >
                  {t("live.step3")}
                </Button>
              </div>
            )}
          </div>
        </Card>
      )}

      {enabled && (
        <div className="grid gap-4 lg:grid-cols-[320px_1fr]">
          <Card>
            <h2 className="text-base font-semibold text-white">{t("live.order.title")}</h2>
            <div className="mt-3 flex flex-col gap-2">
              <label className="flex flex-col gap-1 text-xs text-mist-400">
                {t("live.order.symbol")}
                <input
                  value={form.symbol}
                  onChange={(event) => {
                    setForm({ ...form, symbol: event.target.value.toUpperCase() });
                  }}
                  className="rounded-md border border-ink-600 bg-ink-900 px-2 py-1.5 text-sm text-mist-200"
                />
              </label>
              <div className="grid grid-cols-2 gap-2">
                <label className="flex flex-col gap-1 text-xs text-mist-400">
                  {t("live.order.side")}
                  <select
                    value={form.side}
                    onChange={(event) => {
                      setForm({ ...form, side: event.target.value as "buy" | "sell" });
                    }}
                    className="rounded-md border border-ink-600 bg-ink-900 px-2 py-1.5 text-sm text-mist-200"
                  >
                    <option value="buy">{t("live.order.buy")}</option>
                    <option value="sell">{t("live.order.sell")}</option>
                  </select>
                </label>
                <label className="flex flex-col gap-1 text-xs text-mist-400">
                  {t("live.order.qty")}
                  <input
                    type="number"
                    min={0}
                    step="any"
                    value={form.qty}
                    onChange={(event) => {
                      setForm({ ...form, qty: Number(event.target.value) });
                    }}
                    className="rounded-md border border-ink-600 bg-ink-900 px-2 py-1.5 text-sm text-mist-200"
                  />
                </label>
              </div>
              <div className="grid grid-cols-2 gap-2">
                <label className="flex flex-col gap-1 text-xs text-mist-400">
                  {t("live.order.type")}
                  <select
                    value={form.order_type}
                    onChange={(event) => {
                      setForm({
                        ...form,
                        order_type: event.target.value as "market" | "limit",
                      });
                    }}
                    className="rounded-md border border-ink-600 bg-ink-900 px-2 py-1.5 text-sm text-mist-200"
                  >
                    <option value="limit">{t("live.order.limit")}</option>
                    <option value="market">{t("live.order.market")}</option>
                  </select>
                </label>
                <label className="flex flex-col gap-1 text-xs text-mist-400">
                  {t("live.order.price")}
                  <input
                    type="number"
                    min={0}
                    step="any"
                    disabled={form.order_type === "market"}
                    value={form.price ?? ""}
                    onChange={(event) => {
                      setForm({ ...form, price: Number(event.target.value) });
                    }}
                    className="rounded-md border border-ink-600 bg-ink-900 px-2 py-1.5 text-sm text-mist-200 disabled:opacity-50"
                  />
                </label>
              </div>
              <Button disabled={place.isPending} onClick={submitOrder}>
                {place.isPending ? t("live.order.sending") : t("live.order.submit")}
              </Button>
              {place.data !== undefined && (
                <p className="text-xs text-emerald-300">
                  {t("live.order.placed", { id: place.data.order_id })}
                </p>
              )}
            </div>
          </Card>

          <Card className="overflow-x-auto p-0">
            <div className="px-4 py-3">
              <h2 className="text-base font-semibold text-white">{t("live.positions")}</h2>
            </div>
            {positions.data !== undefined && positions.data.length === 0 ? (
              <p className="px-4 pb-4 text-sm text-mist-400">{t("live.positions.empty")}</p>
            ) : (
              <table className="w-full min-w-[560px] text-left text-sm">
                <thead className="border-y border-ink-700/70 text-[11px] uppercase tracking-wider text-mist-400">
                  <tr>
                    <th className="px-4 py-2 font-medium">{t("live.order.symbol")}</th>
                    <th className="px-4 py-2 font-medium">{t("live.order.qty")}</th>
                    <th className="px-4 py-2 font-medium">{t("live.position.mark")}</th>
                    <th className="px-4 py-2 font-medium">{t("live.position.upnl")}</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-ink-700/60">
                  {(positions.data ?? []).map((position) => (
                    <tr key={position.symbol}>
                      <td className="px-4 py-2 text-mist-200">{position.symbol}</td>
                      <td className="px-4 py-2 font-mono text-xs text-mist-200">{position.qty}</td>
                      <td className="px-4 py-2 font-mono text-xs text-mist-400">
                        {position.mark_price.toFixed(4)}
                      </td>
                      <td className="px-4 py-2 font-mono text-xs text-mist-400">
                        {position.unrealized_pnl.toFixed(2)}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
            <div className="flex items-center justify-between px-4 py-3">
              <h2 className="text-base font-semibold text-white">{t("live.openOrders")}</h2>
              <span className="text-xs text-mist-400">
                {t("live.balanceAvailable")}: {money(balance.data?.available)}
              </span>
            </div>
            <table className="w-full min-w-[560px] text-left text-sm">
              <thead className="border-y border-ink-700/70 text-[11px] uppercase tracking-wider text-mist-400">
                <tr>
                  <th className="px-4 py-2 font-medium">#</th>
                  <th className="px-4 py-2 font-medium">{t("live.order.symbol")}</th>
                  <th className="px-4 py-2 font-medium">{t("live.order.side")}</th>
                  <th className="px-4 py-2 font-medium">{t("live.order.qty")}</th>
                  <th className="px-4 py-2 font-medium">{t("live.order.status")}</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-ink-700/60">
                {(orders.data ?? []).map((order) => (
                  <tr key={order.order_id}>
                    <td className="px-4 py-2 font-mono text-xs text-mist-400">{order.order_id}</td>
                    <td className="px-4 py-2 text-mist-200">{order.symbol}</td>
                    <td className="px-4 py-2 font-mono text-xs text-mist-200">{order.side}</td>
                    <td className="px-4 py-2 font-mono text-xs text-mist-200">{order.qty}</td>
                    <td className="px-4 py-2 text-xs text-mist-400">{order.status}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </Card>
        </div>
      )}
    </div>
  );
}
