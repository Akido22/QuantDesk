import { apiDownload, apiRequest } from "./client";
import type { Timeframe } from "./market";

export type OptimizationSampler = "grid" | "random" | "optuna";
export type OptimizationObjective =
  | "sharpe"
  | "total_return_pct"
  | "profit_factor"
  | "calmar"
  | "expectancy";

export interface OptimizationRequest {
  strategy_key: string;
  instrument_ids: number[];
  timeframe: Timeframe;
  start: string;
  end: string;
  objective: OptimizationObjective;
  sampler: OptimizationSampler;
  trials: number;
  train_days: number;
  test_days: number;
  step_days: number;
  anchored: boolean;
  workers: number;
  initial_cash: number;
}

export interface OptimizationJob {
  job_id: number;
  status: string;
  strategy_key: string;
  timeframe: string;
  instrument_ids: number[];
  period: { start: string; end: string };
  objective: string;
  sampler: string;
  trials: number;
  train_days: number;
  test_days: number;
  step_days: number;
  anchored: boolean;
  workers: number;
  status_detail: {
    progress_done: number;
    progress_total: number;
    progress_pct: number;
    cancel_requested: boolean;
    elapsed_seconds: number;
  };
  best_params: Record<string, unknown> | null;
  metrics: Record<string, unknown> | null;
  error: string | null;
  created_at: string;
  started_at: string | null;
  finished_at: string | null;
}

export interface OptimizationWindow {
  index: number;
  is: { start: string; end: string };
  oos: { start: string; end: string };
  skipped: boolean;
  reason?: string;
  best_params?: Record<string, unknown>;
  is_metrics?: Record<string, number>;
  oos_metrics?: Record<string, number>;
  trials?: number;
}

export interface OptimizationReport {
  job_id: number;
  strategy_key: string;
  timeframe: string;
  instrument_ids: number[];
  period: { start: string; end: string };
  config: Record<string, unknown>;
  windows: OptimizationWindow[];
  windows_count: number;
  skipped_windows: number;
  aggregate_oos: Record<string, number>;
  multiple_testing: Record<string, number | string>;
  trials_total: number;
  last_best_params: Record<string, unknown> | null;
}

export function createOptimization(request: OptimizationRequest): Promise<{ job_id: number; status: string }> {
  return apiRequest<{ job_id: number; status: string }>("/optimizations", {
    method: "POST",
    body: JSON.stringify(request),
  });
}

export function fetchOptimizationJobs(limit = 50): Promise<OptimizationJob[]> {
  return apiRequest<OptimizationJob[]>(`/optimizations?limit=${limit}`);
}

export function fetchOptimizationJob(jobId: number): Promise<OptimizationJob> {
  return apiRequest<OptimizationJob>(`/optimizations/${jobId}`);
}

export function fetchOptimizationReport(jobId: number): Promise<OptimizationReport> {
  return apiRequest<OptimizationReport>(`/optimizations/${jobId}/report`);
}

export function cancelOptimization(jobId: number): Promise<{ job_id: number; cancelled: boolean; status: string }> {
  return apiRequest<{ job_id: number; cancelled: boolean; status: string }>(
    `/optimizations/${jobId}/cancel`,
    { method: "POST" },
  );
}

export function downloadOptimizationTrials(jobId: number): Promise<Blob> {
  return apiDownload(`/optimizations/${jobId}/export.csv`);
}
