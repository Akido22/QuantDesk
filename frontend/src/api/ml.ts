import { apiRequest } from "./client";

export interface MLModelStatus {
  trained: boolean;
  model_id?: number;
  active?: boolean;
  model_path: string;
  metadata?: {
    instrument_id?: number;
    symbol?: string;
    timeframe?: string;
    horizon?: number;
    rows?: number;
    threshold?: number;
    trained_at?: string;
    metrics?: Record<string, number>;
  };
  features?: string[];
}

export interface MLModelRecord {
  id: number;
  instrument_id: number;
  symbol: string;
  timeframe: string;
  horizon: number;
  threshold: number;
  rows: number;
  metrics: Record<string, number>;
  path: string;
  is_active: boolean;
  created_at: string;
}

export interface MLTrainRequest {
  instrument_id: number;
  timeframe: string;
  horizon: number;
  threshold: number;
}

export interface MLTrainResult {
  status: string;
  model_id: number;
  active: boolean;
  model_path: string;
  instrument: { id: number; symbol: string };
  timeframe: string;
  horizon: number;
  rows: number;
  metrics: Record<string, number>;
  last_ts: string | null;
}

export function fetchMLModel(instrumentId?: number, timeframe?: string): Promise<MLModelStatus> {
  const params = new URLSearchParams();
  if (instrumentId !== undefined) {
    params.set("instrument_id", String(instrumentId));
  }
  if (timeframe !== undefined) {
    params.set("timeframe", timeframe);
  }
  const query = params.toString();
  return apiRequest<MLModelStatus>(`/ml/model${query ? `?${query}` : ""}`);
}

export function fetchMLModels(): Promise<MLModelRecord[]> {
  return apiRequest<MLModelRecord[]>("/ml/models");
}

export function activateMLModel(modelId: number): Promise<MLModelRecord> {
  return apiRequest<MLModelRecord>(`/ml/models/${modelId}/activate`, { method: "POST" });
}

export function trainMLModel(payload: MLTrainRequest): Promise<MLTrainResult> {
  return apiRequest<MLTrainResult>("/ml/train", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}
export function deleteMLModel(modelId: number): Promise<MLModelRecord> {
  return apiRequest<MLModelRecord>(`/ml/models/${modelId}`, { method: "DELETE" });
}
export interface MLWalkForwardRequest {
  instrument_id: number;
  timeframe: string;
  horizon: number;
  windows: number;
  threshold: number;
}

export interface MLWalkForwardFold {
  fold: number;
  train_rows: number;
  test_rows: number;
  metrics: Record<string, number>;
}

export interface MLWalkForwardResult {
  status: string;
  instrument: { id: number; symbol: string };
  timeframe: string;
  horizon: number;
  rows: number;
  windows: number;
  threshold: number;
  aggregate: Record<string, number>;
  folds: MLWalkForwardFold[];
}

export interface MLPruneResult {
  status: string;
  removed: number[];
  count: number;
}

export function walkForwardML(payload: MLWalkForwardRequest): Promise<MLWalkForwardResult> {
  return apiRequest<MLWalkForwardResult>("/ml/walk-forward", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export function pruneMLModels(keep: number): Promise<MLPruneResult> {
  return apiRequest<MLPruneResult>(`/ml/models/prune?keep=${keep}`, { method: "POST" });
}
