import { useState } from "react";

import type {
  IndicatorInfo,
  StrategyDefinition,
  StrategyMode,
  StrategyRule,
  StrategyScan,
  StrategySignalRecord,
} from "../api/strategyDefinitions";
import { Badge } from "../components/ui/Badge";
import type { BadgeTone } from "../components/ui/Badge";
import { Button } from "../components/ui/Button";
import { Card } from "../components/ui/Card";
import { Input } from "../components/ui/Input";
import { useI18n } from "../hooks/useI18n";
import { useInstruments } from "../hooks/useMarket";
import {
  useCreateStrategyDefinition,
  useDeleteStrategyDefinition,
  useExecuteStrategyDefinition,
  useIndicatorCatalog,
  useStrategyDefinitionSignals,
  useScanStrategyDefinition,
  useStrategyDefinitions,
} from "../hooks/useStrategyDefinitions";

const TIMEFRAMES = ["1m", "5m", "15m", "30m", "1h", "4h", "1d"] as const;

function modeTone(mode: StrategyMode): BadgeTone {
  if (mode === "live") {
    return "danger";
  }
  if (mode === "paper") {
    return "warning";
  }
  return "info";
}

function defaultRule(meta: IndicatorInfo): StrategyRule {
  return {
    kind: meta.kind,
    params: meta.params.map((param) => param.default),
    condition: meta.conditions[0] ?? "",
    value: meta.conditions[0] === "above" || meta.conditions[0] === "below" ? 50 : null,
  };
}

function ExecutionHistory({ definitionId }: { definitionId: number }) {
  const { t } = useI18n();
  const history = useStrategyDefinitionSignals(definitionId);
  const rows: StrategySignalRecord[] = history.data ?? [];
  if (rows.length === 0) {
    return null;
  }
  return (
    <div className="mt-2 flex flex-col gap-1 border-t border-ink-700/70 pt-2 text-xs text-mist-400">
      <span className="uppercase tracking-wide">{t("strategies.history")}</span>
      {rows.slice(0, 5).map((row) => (
        <span key={row.id} className="font-mono">
          {row.created_at.slice(0, 16)} · {row.side.toUpperCase()} · {row.qty} · {row.status}
          {row.order_ref !== null ? ` · #${row.order_ref}` : ""}
          {row.message !== null ? ` · ${row.message}` : ""}
        </span>
      ))}
    </div>
  );
}


export function StrategiesPage() {
  const { t } = useI18n();
  const definitions = useStrategyDefinitions();
  const catalog = useIndicatorCatalog();
  const instruments = useInstruments("1h");
  const createDefinition = useCreateStrategyDefinition();
  const deleteDefinition = useDeleteStrategyDefinition();
  const scanDefinition = useScanStrategyDefinition();
  const executeDefinition = useExecuteStrategyDefinition();
  const [qty, setQty] = useState(1);
  const [execution, setExecution] = useState<string | null>(null);

  const [creating, setCreating] = useState(false);
  const [name, setName] = useState("");
  const [instrumentId, setInstrumentId] = useState(0);
  const [timeframe, setTimeframe] = useState<(typeof TIMEFRAMES)[number]>("1h");
  const [mode, setMode] = useState<StrategyMode>("signal");
  const [direction, setDirection] = useState<"both" | "buy" | "sell">("both");
  const [minMatches, setMinMatches] = useState(2);
  const [rules, setRules] = useState<StrategyRule[]>([]);
  const [scan, setScan] = useState<{ id: number; result: StrategyScan } | null>(null);
  const [error, setError] = useState<string | null>(null);

  const metas = catalog.data ?? [];
  const selectedInstrument = instruments.data?.find((item) => item.id === instrumentId);

  const openForm = (): void => {
    setCreating(true);
    setError(null);
    setName("");
    setInstrumentId((current) => current || instruments.data?.[0]?.id || 0);
    setTimeframe("1h");
    setMode("signal");
    setDirection("both");
    setMinMatches(2);
    setRules(metas.slice(0, 2).map(defaultRule));
  };

  const updateRule = (index: number, patch: Partial<StrategyRule>): void => {
    setRules((current) => current.map((rule, position) => (position === index ? { ...rule, ...patch } : rule)));
  };

  const changeKind = (index: number, kind: string): void => {
    const meta = metas.find((item) => item.kind === kind);
    if (meta !== undefined) {
      updateRule(index, defaultRule(meta));
    }
  };

  const changeCondition = (index: number, condition: string): void => {
    const needsValue = condition === "above" || condition === "below";
    const rule = rules[index];
    updateRule(index, {
      condition,
      value: needsValue ? (rule.value ?? 50) : null,
    });
  };

  const handleCreate = (): void => {
    setError(null);
    createDefinition.mutate(
      {
        name: name.trim(),
        instrument_id: instrumentId,
        provider: null,
        timeframe,
        mode,
        min_matches: minMatches,
        require_no_conflict: true,
        direction,
        rules,
      },
      {
        onSuccess: () => {
          setCreating(false);
          setRules([]);
        },
        onError: (caught) => {
          setError(caught.message);
        },
      },
    );
  };

  const handleScan = (definition: StrategyDefinition): void => {
    setError(null);
    scanDefinition.mutate(definition.id, {
      onSuccess: (result) => {
        setScan({ id: definition.id, result });
      },
      onError: (caught) => {
        setError(caught.message);
      },
    });
  };

  const handleExecute = (definition: StrategyDefinition): void => {
    if (!window.confirm(t("strategies.execute.confirm"))) {
      return;
    }
    setError(null);
    setExecution(null);
    executeDefinition.mutate(
      { id: definition.id, qty },
      {
        onSuccess: (result) => {
          setExecution(
            t("strategies.execute.done", {
              side: result.side,
              qty: result.qty,
              status: result.status,
            }),
          );
        },
        onError: (caught) => {
          setError(caught.message);
        },
      },
    );
  };

  return (
    <div className="flex flex-col gap-5">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h1 className="text-2xl font-semibold text-white">{t("strategies.title")}</h1>
          <p className="text-sm text-mist-400">{t("strategies.subtitle")}</p>
        </div>
        <Button onClick={openForm}>{t("strategies.create")}</Button>
      </div>

      {execution !== null && (
        <p role="status" className="rounded-lg border border-emerald-500/40 bg-emerald-500/10 px-3 py-2 text-sm text-emerald-300">
          {execution}
        </p>
      )}

      {error !== null && (
        <p role="alert" className="rounded-lg border border-rose-500/40 bg-rose-500/10 px-3 py-2 text-sm text-rose-300">
          {error}
        </p>
      )}

      {creating && (
        <Card className="flex flex-col gap-4 p-4">
          <h2 className="text-base font-semibold text-white">{t("strategies.form.title")}</h2>
          <div className="grid gap-3 md:grid-cols-3">
            <Input label={t("strategies.form.name")} value={name} onChange={(event) => setName(event.target.value)} />
            <label className="flex flex-col gap-1.5">
              <span className="text-xs font-medium uppercase tracking-wide text-mist-400">
                {t("strategies.form.instrument")}
              </span>
              <select
                className="rounded-lg border border-ink-600 bg-ink-900 px-3 py-2 text-sm text-mist-200"
                value={instrumentId}
                onChange={(event) => setInstrumentId(Number(event.target.value))}
              >
                <option value={0}>{t("strategies.form.choose")}</option>
                {(instruments.data ?? []).map((item) => (
                  <option key={item.id} value={item.id}>
                    {item.symbol}
                  </option>
                ))}
              </select>
            </label>
            <label className="flex flex-col gap-1.5">
              <span className="text-xs font-medium uppercase tracking-wide text-mist-400">
                {t("strategies.form.timeframe")}
              </span>
              <select
                className="rounded-lg border border-ink-600 bg-ink-900 px-3 py-2 text-sm text-mist-200"
                value={timeframe}
                onChange={(event) => setTimeframe(event.target.value as (typeof TIMEFRAMES)[number])}
              >
                {TIMEFRAMES.map((item) => (
                  <option key={item} value={item}>
                    {item}
                  </option>
                ))}
              </select>
            </label>
            <label className="flex flex-col gap-1.5">
              <span className="text-xs font-medium uppercase tracking-wide text-mist-400">
                {t("strategies.form.mode")}
              </span>
              <select
                className="rounded-lg border border-ink-600 bg-ink-900 px-3 py-2 text-sm text-mist-200"
                value={mode}
                onChange={(event) => setMode(event.target.value as StrategyMode)}
              >
                <option value="signal">{t("strategies.mode.signal")}</option>
                <option value="paper">{t("strategies.mode.paper")}</option>
                <option value="live">{t("strategies.mode.live")}</option>
              </select>
            </label>
            <label className="flex flex-col gap-1.5">
              <span className="text-xs font-medium uppercase tracking-wide text-mist-400">
                {t("strategies.form.direction")}
              </span>
              <select
                className="rounded-lg border border-ink-600 bg-ink-900 px-3 py-2 text-sm text-mist-200"
                value={direction}
                onChange={(event) => setDirection(event.target.value as "both" | "buy" | "sell")}
              >
                <option value="both">{t("strategies.direction.both")}</option>
                <option value="buy">{t("strategies.direction.buy")}</option>
                <option value="sell">{t("strategies.direction.sell")}</option>
              </select>
            </label>
            <Input
              label={t("strategies.form.minMatches")}
              type="number"
              min={2}
              max={Math.max(rules.length, 2)}
              value={minMatches}
              onChange={(event) => setMinMatches(Number(event.target.value))}
            />
          </div>

          <div className="flex flex-col gap-3">
            {rules.map((rule, index) => {
              const meta = metas.find((item) => item.kind === rule.kind);
              const needsValue = rule.condition === "above" || rule.condition === "below";
              return (
                <div key={`${rule.kind}-${index}`} className="grid gap-2 rounded-lg border border-ink-700/70 p-3 md:grid-cols-5">
                  <label className="flex flex-col gap-1">
                    <span className="text-[11px] uppercase text-mist-400">{t("strategies.form.indicator")}</span>
                    <select
                      className="rounded-lg border border-ink-600 bg-ink-900 px-2 py-1.5 text-sm text-mist-200"
                      value={rule.kind}
                      onChange={(event) => changeKind(index, event.target.value)}
                    >
                      {metas.map((item) => (
                        <option key={item.kind} value={item.kind}>
                          {item.title}
                        </option>
                      ))}
                    </select>
                  </label>
                  {(meta?.params ?? []).map((param, paramIndex) => (
                    <label key={param.name} className="flex flex-col gap-1">
                      <span className="text-[11px] uppercase text-mist-400">{param.name}</span>
                      <input
                        className="rounded-lg border border-ink-600 bg-ink-900 px-2 py-1.5 text-sm text-mist-200"
                        type="number"
                        min={param.min}
                        max={param.max}
                        step={param.type === "int" ? 1 : "any"}
                        value={rule.params[paramIndex] ?? param.default}
                        onChange={(event) => {
                          const next = [...rule.params];
                          next[paramIndex] = Number(event.target.value);
                          updateRule(index, { params: next });
                        }}
                      />
                    </label>
                  ))}
                  <label className="flex flex-col gap-1">
                    <span className="text-[11px] uppercase text-mist-400">{t("strategies.form.condition")}</span>
                    <select
                      className="rounded-lg border border-ink-600 bg-ink-900 px-2 py-1.5 text-sm text-mist-200"
                      value={rule.condition}
                      onChange={(event) => changeCondition(index, event.target.value)}
                    >
                      {(meta?.conditions ?? []).map((item) => (
                        <option key={item} value={item}>
                          {item}
                        </option>
                      ))}
                    </select>
                  </label>
                  {needsValue && (
                    <label className="flex flex-col gap-1">
                      <span className="text-[11px] uppercase text-mist-400">{t("strategies.form.value")}</span>
                      <input
                        className="rounded-lg border border-ink-600 bg-ink-900 px-2 py-1.5 text-sm text-mist-200"
                        type="number"
                        step="any"
                        value={rule.value ?? 50}
                        onChange={(event) => updateRule(index, { value: Number(event.target.value) })}
                      />
                    </label>
                  )}
                  <div className="flex items-end">
                    <Button
                      variant="ghost"
                      disabled={rules.length <= 2}
                      onClick={() => {
                        const next = rules.filter((_, position) => position !== index);
                        setRules(next);
                        setMinMatches((current) => Math.max(2, Math.min(current, next.length)));
                      }}
                    >
                      {t("strategies.form.remove")}
                    </Button>
                  </div>
                </div>
              );
            })}
            <div className="flex flex-wrap gap-2">
              <Button
                variant="ghost"
                disabled={metas.length === 0 || rules.length >= 6}
                onClick={() => {
                  const meta = metas[rules.length % Math.max(metas.length, 1)];
                  if (meta !== undefined) {
                    setRules((current) => [...current, defaultRule(meta)]);
                    setMinMatches((current) => Math.min(current, rules.length + 1));
                  }
                }}
              >
                {t("strategies.form.addRule")}
              </Button>
              <Button disabled={createDefinition.isPending || instrumentId === 0 || rules.length < 2} onClick={handleCreate}>
                {createDefinition.isPending ? t("strategies.form.saving") : t("strategies.form.save")}
              </Button>
              <Button variant="ghost" onClick={() => setCreating(false)}>
                {t("common.cancel")}
              </Button>
            </div>
            {selectedInstrument !== undefined && (
              <p className="text-xs text-mist-400">
                {t("strategies.form.sourceHint", {
                  source: selectedInstrument.source ?? t("strategies.form.auto"),
                })}
              </p>
            )}
          </div>
        </Card>
      )}

      {definitions.isLoading && <p className="text-sm text-mist-400">{t("common.loading")}</p>}
      {definitions.data?.length === 0 && <p className="text-sm text-mist-400">{t("strategies.empty")}</p>}

      <div className="flex flex-col gap-3">
        {(definitions.data ?? []).map((definition) => {
          const result = scan?.id === definition.id ? scan.result : null;
          return (
            <Card key={definition.id} className="flex flex-col gap-3 p-4">
              <div className="flex flex-wrap items-start justify-between gap-2">
                <div>
                  <h2 className="flex flex-wrap items-center gap-2 text-base font-semibold text-white">
                    {definition.name}
                    <Badge tone={modeTone(definition.mode)}>{t(`strategies.mode.${definition.mode}`)}</Badge>
                    <Badge tone="neutral">{definition.instrument_symbol}</Badge>
                    <Badge tone="info">{definition.timeframe}</Badge>
                  </h2>
                  <p className="mt-1 text-xs text-mist-400">
                    {t("strategies.rulesCount", { count: definition.rules.length, min: definition.min_matches })}
                  </p>
                </div>
                <div className="flex flex-wrap items-center gap-2">
                  <Button variant="ghost" disabled={scanDefinition.isPending} onClick={() => handleScan(definition)}>
                    {scanDefinition.isPending ? t("strategies.scanning") : t("strategies.scan")}
                  </Button>
                  {definition.mode !== "signal" && (
                    <>
                      <input
                        aria-label={t("strategies.execute.qty")}
                        className="w-20 rounded-lg border border-ink-600 bg-ink-900 px-2 py-1.5 text-sm text-mist-200"
                        type="number"
                        min={0.0001}
                        step="any"
                        value={qty}
                        onChange={(event) => setQty(Number(event.target.value))}
                      />
                      <Button
                        variant="ghost"
                        disabled={executeDefinition.isPending}
                        onClick={() => handleExecute(definition)}
                      >
                        {definition.mode === "paper"
                          ? t("strategies.execute.paper")
                          : t("strategies.execute.live")}
                      </Button>
                    </>
                  )}
                  <Button
                    variant="ghost"
                    onClick={() => {
                      if (window.confirm(t("strategies.confirmDelete"))) {
                        deleteDefinition.mutate(definition.id);
                      }
                    }}
                  >
                    {t("common.delete")}
                  </Button>
                </div>
              </div>
              <div className="flex flex-wrap gap-1.5">
                {definition.rules.map((rule, index) => (
                  <span key={`${definition.id}-${index}`} className="rounded bg-ink-800 px-2 py-1 font-mono text-[11px] text-mist-300">
                    {rule.kind}:{rule.params.join(":")} {rule.condition}
                    {rule.value !== null ? ` ${rule.value}` : ""}
                  </span>
                ))}
              </div>
              {result !== null && (
                <div className="rounded-lg border border-ink-700/70 bg-ink-900/60 p-3 text-sm">
                  <div className="flex flex-wrap items-center gap-2">
                    <Badge tone={result.side === "buy" ? "success" : result.side === "sell" ? "danger" : "neutral"}>
                      {result.side === null ? t("strategies.scan.noSignal") : result.side.toUpperCase()}
                    </Badge>
                    <span className="text-mist-300">
                      {t("strategies.scan.summary", {
                        matches: result.matches,
                        bars: result.bars,
                        source: result.source ?? "n/a",
                      })}
                    </span>
                  </div>
                  {result.side !== null && (
                    <p className="mt-2 font-mono text-xs text-mist-300">
                      entry {result.entry?.toFixed(4)} · stop {result.stop?.toFixed(4)} · take {result.take?.toFixed(4)}
                    </p>
                  )}
                  {result.reasons.length > 0 && (
                    <ul className="mt-2 list-inside list-disc text-xs text-mist-400">
                      {result.reasons.map((reason) => (
                        <li key={reason}>{reason}</li>
                      ))}
                    </ul>
                  )}
                </div>
              )}
              <ExecutionHistory definitionId={definition.id} />
            </Card>
          );
        })}
      </div>
    </div>
  );
}
