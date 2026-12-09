import { apiDownload, apiRequest } from "./client";
import type { Timeframe } from "./market";

export interface BacktestAllocation {
  instrument_id: number;
  strategy_key: string;
  weight_pct: number;
}

export interface BacktestRequest {
  strategy_key: string;
  instrument_ids: number[];
  timeframe: Timeframe;
  start: string;
  end: string;
  initial_cash: number;
  position_size_pct: number;
  commission_bps: number;
  spread_bps: number;
  slippage_bps: number;
  max_holding_bars: number;
  participation: number;
  allow_shorts?: boolean;
  allocations?: BacktestAllocation[];
}

export interface RunMetrics {
  initial_cash: number;
  final_equity: number;
  total_return_pct: number;
  cagr_pct: number;
  sharpe: number;
  sortino: number;
  calmar: number;
  max_drawdown_pct: number;
  max_drawdown_days: number;
  recovery_days: number;
  trades: number;
  wins: number;
  losses: number;
  win_rate_pct: number;
  profit_factor: number;
  expectancy: number;
  avg_trade_pct: number;
  best_trade_pct: number;
  worst_trade_pct: number;
  fees_paid: number;
  turnover_pct: number;
  exposure_pct: number;
  [key: string]: number;
}

export interface EquityPoint {
  ts: string;
  equity: number;
  cash: number;
  open_positions: number;
}

export interface TradeRow {
  instrument_id: number;
  side: string;
  qty: number;
  entry_ts: string;
  exit_ts: string;
  entry_price: number;
  exit_price: number;
  gross_pnl: number;
  fees: number;
  pnl: number;
  pnl_pct: number;
  bars_held: number;
  exit_reason: string;
}

export interface BacktestRun {
  run_id: number;
  status: string;
  strategy_key: string;
  timeframe: Timeframe;
  period: { start: string; end: string };
  instruments: { id: number; symbol: string }[];
  metrics: RunMetrics;
  pnl_histogram: Record<string, number>;
  bars_processed: number;
  duration_ms: number;
  result_hash: string;
}

export interface BacktestListItem {
  run_id: number;
  status: string;
  strategy_key: string | null;
  timeframe: Timeframe | null;
  period: { start: string | null; end: string | null };
  instrument_ids: number[];
  started_at: string | null;
  finished_at: string | null;
  metrics: RunMetrics;
  result_hash: string | null;
}

export interface BacktestReport extends BacktestRun {
  strategy: { key: string; name: string; params: Record<string, unknown> };
  params: Record<string, unknown>;
  equity: EquityPoint[];
  trades: TradeRow[];
  fills: Record<string, unknown>[];
}

export function runBacktest(request: BacktestRequest): Promise<BacktestRun> {
  return apiRequest<BacktestRun>("/backtests", {
    method: "POST",
    body: JSON.stringify(request),
  });
}

export function fetchBacktestRuns(limit = 50): Promise<BacktestListItem[]> {
  return apiRequest<BacktestListItem[]>(`/backtests?limit=${limit}`);
}

export function fetchBacktestReport(runId: number): Promise<BacktestReport> {
  return apiRequest<BacktestReport>(`/backtests/${runId}`);
}

export function fetchBacktestComparison(ids: number[]): Promise<BacktestListItem[]> {
  return apiRequest<BacktestListItem[]>(`/backtests/compare?ids=${ids.join(",")}`);
}

export function downloadTradesCsv(runId: number): Promise<Blob> {
  return apiDownload(`/backtests/${runId}/export.csv`);
}

export function fetchBacktestPdf(runId: number): Promise<Blob> {
  return apiDownload(`/backtests/${runId}/export.pdf`);
}


export interface ComparisonEquity {
  run_id: number;
  strategy_key: string | null;
  initial_cash: number | null;
  equity: EquityPoint[];
}

export function fetchComparisonEquity(ids: number[]): Promise<ComparisonEquity[]> {
  return apiRequest<ComparisonEquity[]>(`/backtests/compare/equity?ids=${ids.join(",")}`);
}
