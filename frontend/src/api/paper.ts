import { apiRequest } from "./client";
import type { Timeframe } from "./market";

export interface PaperAccount {
  account_id: number;
  broker: string;
  label: string;
  mode: string;
  currency: string;
  cash: number;
  equity: number;
  initial_balance: number;
  unrealized_pnl: number;
  realized_pnl: number;
  daily_pnl: number;
  open_positions: number;
  as_of: string;
}

export interface PaperPosition {
  instrument_id: number;
  symbol: string;
  asset_class: string;
  qty: number;
  avg_price: number;
  mark_price: number;
  unrealized_pnl: number;
  realized_pnl: number;
}

export interface PaperOrder {
  id: number;
  client_order_id: string;
  instrument_id: number;
  symbol: string;
  side: string;
  type: string;
  qty: number;
  price: number | null;
  stop: number | null;
  take: number | null;
  status: string;
  created_at: string;
  updated_at: string | null;
  error: string | null;
}

export interface RiskLimit {
  name: string;
  scope: string;
  ref_id?: number | null;
  value: number;
  action: "reject" | "reduce_size";
  is_enabled: boolean;
}

export interface PaperOrderRequest {
  instrument_id: number;
  side: "buy" | "sell";
  qty: number;
  timeframe: Timeframe;
  stop?: number;
  take?: number;
  order_type?: "market" | "limit";
  limit_price?: number;
}

export function fetchPaperAccount(timeframe: Timeframe = "1h"): Promise<PaperAccount> {
  return apiRequest<PaperAccount>(`/paper/account?timeframe=${timeframe}`);
}

export function fetchPaperPositions(timeframe: Timeframe = "1h"): Promise<PaperPosition[]> {
  return apiRequest<PaperPosition[]>(`/paper/positions?timeframe=${timeframe}`);
}

export function fetchPaperOrders(limit = 100): Promise<PaperOrder[]> {
  return apiRequest<PaperOrder[]>(`/paper/orders?limit=${limit}`);
}

export function fetchRiskLimits(): Promise<RiskLimit[]> {
  return apiRequest<RiskLimit[]>("/risk/limits");
}

export function placePaperOrder(request: PaperOrderRequest): Promise<PaperOrder> {
  return apiRequest<PaperOrder>("/paper/orders", {
    method: "POST",
    body: JSON.stringify(request),
  });
}

export function updateRiskLimits(limits: RiskLimit[]): Promise<RiskLimit[]> {
  return apiRequest<RiskLimit[]>("/risk/limits", {
    method: "PUT",
    body: JSON.stringify({
      limits: limits.map((item) => ({
        name: item.name,
        value: item.value,
        action: item.action,
        scope: item.scope,
        ...(item.ref_id ? { ref_id: item.ref_id } : {}),
      })),
    }),
  });
}
