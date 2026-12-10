import { apiRequest } from "./client";

export interface LiveBalance {
  currency: string;
  cash: number;
  equity: number;
  available: number;
}

export interface LiveStatus {
  master_enabled: boolean;
  enabled: boolean;
  armed: boolean;
  broker_configured: boolean;
  broker: string | null;
  broker_healthy: boolean;
  environment: string;
  balance: LiveBalance | null;
  confirm_phrase: string;
  arm_ttl_seconds: number;
}

export interface LiveCheck {
  name: string;
  ok: boolean;
}

export interface PreflightResult {
  ok: boolean;
  nonce: string;
  checks: LiveCheck[];
  balance: LiveBalance;
  reconciliation: { checked: number; updated: number; missing: string[] } | null;
}

export interface LivePosition {
  symbol: string;
  qty: number;
  avg_price: number;
  mark_price: number;
  unrealized_pnl: number;
  side: string;
}

export interface LiveOrder {
  order_id: string;
  client_order_id: string;
  symbol: string;
  side: string;
  qty: number;
  filled_qty: number;
  avg_price: number | null;
  status: string;
}

export interface LiveOrderRequest {
  symbol: string;
  side: "buy" | "sell";
  qty: number;
  order_type: "market" | "limit";
  price?: number;
}

export function fetchLiveStatus(): Promise<LiveStatus> {
  return apiRequest<LiveStatus>("/live/status");
}

export function runPreflight(): Promise<PreflightResult> {
  return apiRequest<PreflightResult>("/live/preflight", { method: "POST" });
}

export function armLive(nonce: string): Promise<{ token: string; expires_in: number }> {
  return apiRequest<{ token: string; expires_in: number }>("/live/arm", {
    method: "POST",
    body: JSON.stringify({ nonce }),
  });
}

export function enableLive(token: string, confirm: string): Promise<LiveStatus> {
  return apiRequest<LiveStatus>("/live/enable", {
    method: "POST",
    body: JSON.stringify({ token, confirm }),
  });
}

export function disableLive(): Promise<LiveStatus> {
  return apiRequest<LiveStatus>("/live/disable", { method: "POST" });
}

export function killSwitch(
  flatten = false,
): Promise<{
  cancelled: number;
  failed: string[];
  flattened: number;
  flatten_failed: string[];
  enabled: boolean;
}> {
  const suffix = flatten ? "?flatten=true" : "";
  return apiRequest(`/live/kill-switch${suffix}`, { method: "POST" });
}

export function reconcileLive(): Promise<{ checked: number; updated: number; missing: string[] }> {
  return apiRequest<{ checked: number; updated: number; missing: string[] }>("/live/reconcile", {
    method: "POST",
  });
}

export function fetchLiveBalance(): Promise<LiveBalance> {
  return apiRequest<LiveBalance>("/live/balance");
}

export function fetchLivePositions(): Promise<LivePosition[]> {
  return apiRequest<LivePosition[]>("/live/positions");
}

export function fetchLiveOrders(): Promise<LiveOrder[]> {
  return apiRequest<LiveOrder[]>("/live/orders");
}

export function placeLiveOrder(request: LiveOrderRequest): Promise<LiveOrder> {
  return apiRequest<LiveOrder>("/live/orders", {
    method: "POST",
    body: JSON.stringify(request),
  });
}
export interface LiveReadinessCheck {
  id: string;
  ok: boolean;
  severity: "blocker" | "warning";
  detail: string;
}

export interface LiveReadiness {
  ready: boolean;
  environment: string;
  checks: LiveReadinessCheck[];
  blockers: string[];
  warnings: string[];
}

export function fetchLiveReadiness(): Promise<LiveReadiness> {
  return apiRequest<LiveReadiness>("/live/readiness");
}
