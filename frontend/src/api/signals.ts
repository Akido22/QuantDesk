import { apiRequest } from "./client";
import type { Timeframe } from "./market";

export type SignalSide = "buy" | "sell";

export interface StrategyInfo {
  id: number;
  key: string;
  name: string;
  description: string;
  timeframe: Timeframe;
  params: Record<string, number>;
  mode: string;
  status: string;
}

export interface SignalInfo {
  id: number;
  strategy_id: number;
  strategy_key: string;
  strategy_name: string;
  instrument_id: number;
  symbol: string;
  timeframe: Timeframe;
  side: SignalSide;
  entry: number | null;
  stop: number | null;
  take: number | null;
  confidence: number;
  reasons: string[];
  status: string;
  created_at: string;
  expires_at: string | null;
}

export interface ScreenerResult {
  timeframe: Timeframe;
  instruments_scanned: number;
  strategies_run: number;
  signals_created: number;
  signals_skipped: number;
  errors: number;
  duration_ms: number;
  notifications_sent: number;
  notification_channel: string;
  signals: SignalInfo[];
}

export interface NotificationStatus {
  channel: string;
  channels: string[];
  telegram_enabled: boolean;
  telegram_configured: boolean;
}

export interface SignalFilters {
  status?: string;
  strategyId?: number;
}

export function fetchStrategies(): Promise<StrategyInfo[]> {
  return apiRequest<StrategyInfo[]>("/strategies");
}

export function fetchSignals(filters: SignalFilters = {}): Promise<SignalInfo[]> {
  const params = new URLSearchParams({ limit: "200" });
  if (filters.status !== undefined && filters.status !== "") {
    params.set("status", filters.status);
  }
  if (filters.strategyId !== undefined) {
    params.set("strategy_id", String(filters.strategyId));
  }
  return apiRequest<SignalInfo[]>(`/signals?${params.toString()}`);
}

export function runScreener(
  timeframe: Timeframe,
  strategies: string[] | null,
): Promise<ScreenerResult> {
  return apiRequest<ScreenerResult>("/screener/run", {
    method: "POST",
    body: JSON.stringify({ timeframe, strategies }),
  });
}

export function acknowledgeSignal(signalId: number): Promise<SignalInfo> {
  return apiRequest<SignalInfo>(`/signals/${signalId}/acknowledge`, { method: "POST" });
}

export function fetchNotificationStatus(): Promise<NotificationStatus> {
  return apiRequest<NotificationStatus>("/notifications/status");
}
