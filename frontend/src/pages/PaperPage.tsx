import { useMemo, useState } from "react";

import type { PaperOrderRequest, RiskLimit } from "../api/paper";
import type { Timeframe } from "../api/market";
import { Badge } from "../components/ui/Badge";
import { Button } from "../components/ui/Button";
import { Card } from "../components/ui/Card";
import { useAuth } from "../hooks/useAuth";
import { useI18n } from "../hooks/useI18n";
import { useStrategies } from "../hooks/useSignals";
import { useInstruments } from "../hooks/useMarket";
import {
  usePaperAccount,
  usePaperOrders,
  usePaperPositions,
  usePlacePaperOrder,
  useRiskLimits,
  useUpdateRiskLimits,
} from "../hooks/usePaper";

const TIMEFRAMES: Timeframe[] = ["1h", "4h", "1d"];

function money(value: number): string {
  return value.toFixed(2);
}

export function PaperPage() {
  const { t } = useI18n();
  const { user } = useAuth();
  const instruments = useInstruments("1h");
  const [timeframe, setTimeframe] = useState<Timeframe>("1h");
  const account = usePaperAccount(timeframe);
  const positions = usePaperPositions(timeframe);
  const orders = usePaperOrders(100);
  const limits = useRiskLimits();
  const place = usePlacePaperOrder();
  const saveLimits = useUpdateRiskLimits();
  const strategies = useStrategies();
  const [limitName, setLimitName] = useState("max_order_notional");
  const [limitStrategyId, setLimitStrategyId] = useState<number | null>(null);
  const [limitValue, setLimitValue] = useState("1000");
  const [limitAction, setLimitAction] = useState<RiskLimit["action"]>("reject");

  const [instrumentId, setInstrumentId] = useState<number | null>(null);
  const [side, setSide] = useState<"buy" | "sell">("buy");
  const [qty, setQty] = useState(1);
  const [stop, setStop] = useState("");
  const [orderType, setOrderType] = useState<"market" | "limit">("market");
  const [limitPrice, setLimitPrice] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [limitDraft, setLimitDraft] = useState<RiskLimit[] | null>(null);

  const funded = useMemo(
    () => (instruments.data ?? []).filter((item) => item.depth.bars > 0),
    [instruments.data],
  );

  const effectiveInstrument = instrumentId ?? funded[0]?.id ?? null;
  const effectiveLimits = limitDraft ?? limits.data ?? [];

  const submit = (): void => {
    if (effectiveInstrument === null) {
      return;
    }
    setError(null);
    const request: PaperOrderRequest = {
      instrument_id: effectiveInstrument,
      side,
      qty,
      timeframe,
      order_type: orderType,
      ...(stop.trim() === "" ? {} : { stop: Number(stop) }),
      ...(orderType === "limit" && limitPrice.trim() !== ""
        ? { limit_price: Number(limitPrice) }
        : {}),
    };
    place.mutate(request, {
      onError: (caught) => {
        setError(caught.message);
      },
    });
  };

  return (
    <div className="flex flex-col gap-5">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h1 className="flex items-center gap-2 text-2xl font-semibold text-white">
            {t("paper.title")}
            <Badge tone="info">paper</Badge>
          </h1>
          <p className="text-sm text-mist-400">{t("paper.subtitle")}</p>
        </div>
        <label className="flex items-center gap-2 text-xs text-mist-400">
          {t("paper.timeframe")}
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
      </div>

      {account.data !== undefined && (
        <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-5">
          {[
            { label: t("paper.cash"), value: `${money(account.data.cash)} ${account.data.currency}` },
            { label: t("paper.equity"), value: `${money(account.data.equity)} ${account.data.currency}` },
            { label: t("paper.dailyPnl"), value: money(account.data.daily_pnl), tone: account.data.daily_pnl >= 0 ? "text-emerald-300" : "text-rose-300" },
            { label: t("paper.unrealized"), value: money(account.data.unrealized_pnl), tone: account.data.unrealized_pnl >= 0 ? "text-emerald-300" : "text-rose-300" },
            { label: t("paper.realized"), value: money(account.data.realized_pnl), tone: "text-mist-200" },
          ].map((card) => (
            <div key={card.label} className="rounded-lg border border-ink-700/70 bg-ink-900/70 p-3">
              <p className="text-[11px] uppercase tracking-wide text-mist-400">{card.label}</p>
              <p className={`mt-1 font-mono text-lg ${card.tone ?? "text-white"}`}>{card.value}</p>
            </div>
          ))}
        </div>
      )}

      <div className="grid gap-4 lg:grid-cols-[320px_1fr]">
        <Card>
          <h2 className="text-base font-semibold text-white">{t("paper.order.title")}</h2>
          <div className="mt-3 flex flex-col gap-3">
            <label className="flex flex-col gap-1 text-xs text-mist-400">
              {t("paper.order.instrument")}
              <select
                value={effectiveInstrument ?? ""}
                onChange={(event) => {
                  setInstrumentId(Number(event.target.value));
                }}
                className="rounded-md border border-ink-600 bg-ink-900 px-2 py-1.5 text-sm text-mist-200"
              >
                {funded.map((instrument) => (
                  <option key={instrument.id} value={instrument.id}>
                    {instrument.symbol}
                  </option>
                ))}
              </select>
            </label>
            <div className="grid grid-cols-2 gap-2">
              <label className="flex flex-col gap-1 text-xs text-mist-400">
                {t("paper.order.side")}
                <select
                  value={side}
                  onChange={(event) => {
                    setSide(event.target.value as "buy" | "sell");
                  }}
                  className="rounded-md border border-ink-600 bg-ink-900 px-2 py-1.5 text-sm text-mist-200"
                >
                  <option value="buy">{t("paper.order.buy")}</option>
                  <option value="sell">{t("paper.order.sell")}</option>
                </select>
              </label>
              <label className="flex flex-col gap-1 text-xs text-mist-400">
                {t("paper.order.qty")}
                <input
                  type="number"
                  min={0}
                  step="any"
                  value={qty}
                  onChange={(event) => {
                    setQty(Number(event.target.value));
                  }}
                  className="rounded-md border border-ink-600 bg-ink-900 px-2 py-1.5 text-sm text-mist-200"
                />
              </label>
            </div>
            <div className="grid grid-cols-2 gap-2">
              <label className="flex flex-col gap-1 text-xs text-mist-400">
                {t("paper.order.type")}
                <select
                  value={orderType}
                  onChange={(event) => {
                    setOrderType(event.target.value as "market" | "limit");
                  }}
                  className="rounded-md border border-ink-600 bg-ink-900 px-2 py-1.5 text-sm text-mist-200"
                >
                  <option value="market">{t("paper.order.market")}</option>
                  <option value="limit">{t("paper.order.limit")}</option>
                </select>
              </label>
              <label className="flex flex-col gap-1 text-xs text-mist-400">
                {t("paper.order.limitPrice")}
                <input
                  type="number"
                  min={0}
                  step="any"
                  disabled={orderType !== "limit"}
                  value={limitPrice}
                  onChange={(event) => {
                    setLimitPrice(event.target.value);
                  }}
                  className="rounded-md border border-ink-600 bg-ink-900 px-2 py-1.5 text-sm text-mist-200 disabled:opacity-50"
                />
              </label>
            </div>
            <label className="flex flex-col gap-1 text-xs text-mist-400">
              {t("paper.order.stop")}
              <input
                type="number"
                min={0}
                step="any"
                value={stop}
                onChange={(event) => {
                  setStop(event.target.value);
                }}
                className="rounded-md border border-ink-600 bg-ink-900 px-2 py-1.5 text-sm text-mist-200"
              />
            </label>
            <Button disabled={place.isPending || effectiveInstrument === null} onClick={submit}>
              {place.isPending ? t("paper.order.sending") : t("paper.order.submit")}
            </Button>
            {error !== null && (
              <p role="alert" className="text-xs text-rose-300">
                {error}
              </p>
            )}
            <p className="text-[11px] text-mist-400">{t("paper.order.hint")}</p>
          </div>
        </Card>

        <Card className="overflow-x-auto p-0">
          <div className="px-4 py-3">
            <h2 className="text-base font-semibold text-white">{t("paper.positions")}</h2>
          </div>
          {positions.data !== undefined && positions.data.length === 0 ? (
            <p className="px-4 pb-4 text-sm text-mist-400">{t("paper.positions.empty")}</p>
          ) : (
            <table className="w-full min-w-[640px] text-left text-sm">
              <thead className="border-y border-ink-700/70 text-[11px] uppercase tracking-wider text-mist-400">
                <tr>
                  <th className="px-4 py-2 font-medium">{t("paper.position.symbol")}</th>
                  <th className="px-4 py-2 font-medium">{t("paper.position.qty")}</th>
                  <th className="px-4 py-2 font-medium">{t("paper.position.avg")}</th>
                  <th className="px-4 py-2 font-medium">{t("paper.position.mark")}</th>
                  <th className="px-4 py-2 font-medium">{t("paper.position.unrealized")}</th>
                  <th className="px-4 py-2 font-medium">{t("paper.position.realized")}</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-ink-700/60">
                {(positions.data ?? []).map((position) => (
                  <tr key={position.instrument_id}>
                    <td className="px-4 py-2 text-mist-200">{position.symbol}</td>
                    <td className="px-4 py-2 font-mono text-xs text-mist-200">{position.qty}</td>
                    <td className="px-4 py-2 font-mono text-xs text-mist-400">
                      {position.avg_price.toFixed(4)}
                    </td>
                    <td className="px-4 py-2 font-mono text-xs text-mist-400">
                      {position.mark_price.toFixed(4)}
                    </td>
                    <td
                      className={`px-4 py-2 font-mono text-xs ${
                        position.unrealized_pnl >= 0 ? "text-emerald-300" : "text-rose-300"
                      }`}
                    >
                      {money(position.unrealized_pnl)}
                    </td>
                    <td className="px-4 py-2 font-mono text-xs text-mist-400">
                      {money(position.realized_pnl)}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </Card>
      </div>

      <Card className="overflow-x-auto p-0">
        <div className="px-4 py-3">
          <h2 className="text-base font-semibold text-white">{t("paper.orders")}</h2>
        </div>
        <table className="w-full min-w-[760px] text-left text-sm">
          <thead className="border-y border-ink-700/70 text-[11px] uppercase tracking-wider text-mist-400">
            <tr>
              <th className="px-4 py-2 font-medium">#</th>
              <th className="px-4 py-2 font-medium">{t("paper.order.symbol")}</th>
              <th className="px-4 py-2 font-medium">{t("paper.order.side")}</th>
              <th className="px-4 py-2 font-medium">{t("paper.order.qty")}</th>
              <th className="px-4 py-2 font-medium">{t("paper.order.price")}</th>
              <th className="px-4 py-2 font-medium">{t("paper.order.status")}</th>
              <th className="px-4 py-2 font-medium">{t("paper.order.reason")}</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-ink-700/60">
            {(orders.data ?? []).map((order) => (
              <tr key={order.id}>
                <td className="px-4 py-2 font-mono text-xs text-mist-400">{order.id}</td>
                <td className="px-4 py-2 text-mist-200">{order.symbol}</td>
                <td className="px-4 py-2 font-mono text-xs text-mist-200">{order.side}</td>
                <td className="px-4 py-2 font-mono text-xs text-mist-200">{order.qty}</td>
                <td className="px-4 py-2 font-mono text-xs text-mist-400">
                  {order.price?.toFixed(4) ?? "—"}
                </td>
                <td className="px-4 py-2">
                  <Badge
                    tone={
                      order.status === "filled"
                        ? "success"
                        : order.status === "rejected"
                          ? "danger"
                          : "warning"
                    }
                  >
                    {order.status}
                  </Badge>
                </td>
                <td className="max-w-[320px] px-4 py-2 text-xs text-mist-400">
                  {order.error ?? ""}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </Card>

      <Card>
        <div className="flex items-center justify-between">
          <h2 className="text-base font-semibold text-white">{t("paper.limits.title")}</h2>
          {user?.role === "admin" && (
            <Button
              variant="ghost"
              disabled={saveLimits.isPending || limitDraft === null}
              onClick={() => {
                saveLimits.mutate(effectiveLimits, {
                  onSuccess: (updated) => {
                    setLimitDraft(updated);
                  },
                });
              }}
            >
              {t("paper.limits.save")}
            </Button>
          )}
        </div>
        <p className="mt-1 text-xs text-mist-400">{t("paper.limits.hint")}</p>
        {saveLimits.isError && (
          <p className="mt-2 text-xs text-rose-300">{saveLimits.error.message}</p>
        )}
        <div className="mt-3 overflow-x-auto">
          <table className="w-full min-w-[560px] text-left text-sm">
            <thead className="text-[11px] uppercase tracking-wider text-mist-400">
              <tr>
                <th className="py-2 pr-4 font-medium">{t("paper.limits.scope")}</th>
                <th className="py-2 pr-4 font-medium">{t("paper.limits.name")}</th>
                <th className="py-2 pr-4 font-medium">{t("paper.limits.value")}</th>
                <th className="py-2 pr-4 font-medium">{t("paper.limits.action")}</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-ink-700/60">
              {effectiveLimits.map((limit) => (
                <tr key={`${limit.scope}-${limit.ref_id ?? "-"}-${limit.name}`}>
                  <td className="py-2 pr-4 text-xs text-mist-400">
                    {limit.scope === "strategy" ? `strategy #${limit.ref_id}` : limit.scope}
                  </td>
                  <td className="py-2 pr-4 font-mono text-xs text-mist-200">{limit.name}</td>
                  <td className="py-2 pr-4">
                    <input
                      type="number"
                      min={0}
                      step="any"
                      disabled={user?.role !== "admin"}
                      value={limit.value}
                      onChange={(event) => {
                        const next = effectiveLimits.map((item) =>
                          item.scope === limit.scope &&
                          item.ref_id === limit.ref_id &&
                          item.name === limit.name
                            ? { ...item, value: Number(event.target.value) }
                            : item,
                        );
                        setLimitDraft(next);
                      }}
                      className="w-28 rounded-md border border-ink-600 bg-ink-900 px-2 py-1 font-mono text-xs text-mist-200 disabled:opacity-60"
                    />
                  </td>
                  <td className="py-2 pr-4">
                    <select
                      value={limit.action}
                      disabled={user?.role !== "admin"}
                      onChange={(event) => {
                        const next = effectiveLimits.map((item) =>
                          item.scope === limit.scope &&
                          item.ref_id === limit.ref_id &&
                          item.name === limit.name
                            ? { ...item, action: event.target.value as RiskLimit["action"] }
                            : item,
                        );
                        setLimitDraft(next);
                      }}
                      className="rounded-md border border-ink-600 bg-ink-900 px-2 py-1 text-xs text-mist-200 disabled:opacity-60"
                    >
                      <option value="reject">reject</option>
                      <option value="reduce_size">reduce_size</option>
                    </select>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        {user?.role === "admin" && (
          <div className="mt-4 flex flex-wrap items-end gap-2 border-t border-ink-700/60 pt-3">
            <label className="flex flex-col gap-1 text-xs text-mist-400">
              {t("paper.limits.strategy")}
              <select
                value={limitStrategyId ?? ""}
                onChange={(event) => {
                  setLimitStrategyId(Number(event.target.value));
                }}
                className="rounded-md border border-ink-600 bg-ink-900 px-2 py-1 text-xs text-mist-200"
              >
                <option value="">—</option>
                {(strategies.data ?? []).map((strategy) => (
                  <option key={strategy.id} value={strategy.id}>
                    {strategy.name}
                  </option>
                ))}
              </select>
            </label>
            <label className="flex flex-col gap-1 text-xs text-mist-400">
              {t("paper.limits.name")}
              <select
                value={limitName}
                onChange={(event) => {
                  setLimitName(event.target.value);
                }}
                className="rounded-md border border-ink-600 bg-ink-900 px-2 py-1 text-xs text-mist-200"
              >
                {effectiveLimits
                  .filter((item) => item.scope === "global")
                  .map((item) => (
                    <option key={item.name} value={item.name}>
                      {item.name}
                    </option>
                  ))}
              </select>
            </label>
            <label className="flex flex-col gap-1 text-xs text-mist-400">
              {t("paper.limits.value")}
              <input
                type="number"
                min={0}
                step="any"
                value={limitValue}
                onChange={(event) => {
                  setLimitValue(event.target.value);
                }}
                className="w-24 rounded-md border border-ink-600 bg-ink-900 px-2 py-1 text-xs text-mist-200"
              />
            </label>
            <label className="flex flex-col gap-1 text-xs text-mist-400">
              {t("paper.limits.action")}
              <select
                value={limitAction}
                onChange={(event) => {
                  setLimitAction(event.target.value as RiskLimit["action"]);
                }}
                className="rounded-md border border-ink-600 bg-ink-900 px-2 py-1 text-xs text-mist-200"
              >
                <option value="reject">reject</option>
                <option value="reduce_size">reduce_size</option>
              </select>
            </label>
            <Button
              variant="ghost"
              disabled={limitStrategyId === null}
              onClick={() => {
                const next: RiskLimit = {
                  name: limitName,
                  scope: "strategy",
                  ref_id: limitStrategyId,
                  value: Number(limitValue),
                  action: limitAction,
                  is_enabled: true,
                };
                setLimitDraft([...effectiveLimits, next]);
              }}
            >
              {t("paper.limits.add")}
            </Button>
          </div>
        )}
      </Card>
    </div>
  );
}
