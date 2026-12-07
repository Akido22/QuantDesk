import { apiRequest } from "./client";
import type { Timeframe } from "./market";

export type StrategyMode = "signal" | "paper" | "live";
export type StrategyDirection = "both" | "buy" | "sell";
export type StrategyStatus = "active" | "paused";

export interface IndicatorParamInfo {
  name: string;
  type: "int" | "float";
  default: number;
  min: number;
  max: number;
}

export interface IndicatorInfo {
  kind: string;
  title: string;
  params: IndicatorParamInfo[];
  conditions: string[];
  warmup: number;
  description: string;
}

export interface StrategyRule {
  kind: string;
  params: number[];
  condition: string;
  value: number | null;
}

export interface StrategyDefinition {
  id: number;
  name: string;
  instrument_id: number;
  instrument_symbol: string;
  provider: string | null;
  timeframe: Timeframe;
  mode: StrategyMode;
  min_matches: number;
  require_no_conflict: boolean;
  direction: StrategyDirection;
  rules: StrategyRule[];
  status: StrategyStatus;
  created_at: string;
  updated_at: string;
}

export interface StrategyDefinitionCreate {
  name: string;
  instrument_id: number;
  provider: string | null;
  timeframe: Timeframe;
  mode: StrategyMode;
  min_matches: number;
  require_no_conflict: boolean;
  direction: StrategyDirection;
  rules: StrategyRule[];
}

export interface StrategyScan {
  strategy_id: number;
  instrument_id: number;
  instrument_symbol: string;
  timeframe: Timeframe;
  source: string | null;
  bars: number;
  side: "buy" | "sell" | null;
  matches: number;
  confidence: number;
  reasons: string[];
  rule_sides: number[];
  entry: number | null;
  stop: number | null;
  take: number | null;
}

export function fetchIndicatorCatalog(): Promise<IndicatorInfo[]> {
  return apiRequest<IndicatorInfo[]>("/indicators");
}

export function fetchStrategyDefinitions(): Promise<StrategyDefinition[]> {
  return apiRequest<StrategyDefinition[]>("/strategies/definitions");
}

export function createStrategyDefinition(
  body: StrategyDefinitionCreate,
): Promise<StrategyDefinition> {
  return apiRequest<StrategyDefinition>("/strategies/definitions", {
    method: "POST",
    body: JSON.stringify(body),
  });
}

export function deleteStrategyDefinition(id: number): Promise<void> {
  return apiRequest<void>(`/strategies/definitions/${id}`, { method: "DELETE" });
}

export function executeStrategyDefinition(
  id: number,
  qty: number,
): Promise<StrategyExecution> {
  return apiRequest<StrategyExecution>(`/strategies/definitions/${id}/execute`, {
    method: "POST",
    body: JSON.stringify({ qty, confirm: true }),
  });
}

export function fetchStrategyDefinitionSignals(
  id: number,
): Promise<StrategySignalRecord[]> {
  return apiRequest<StrategySignalRecord[]>(`/strategies/definitions/${id}/signals`);
}

export function scanStrategyDefinition(id: number): Promise<StrategyScan> {
  return apiRequest<StrategyScan>(`/strategies/definitions/${id}/scan`, {
    method: "POST",
  });
}

export interface StrategyExecution {
  definition_id: number;
  side: string;
  qty: number;
  status: string;
  order_ref: string | null;
  message: string | null;
}

export interface StrategySignalRecord {
  id: number;
  definition_id: number;
  instrument_id: number;
  side: string;
  entry: number;
  stop: number;
  take: number;
  confidence: number;
  qty: number;
  reasons: string[];
  status: string;
  order_ref: string | null;
  message: string | null;
  created_at: string;
}
