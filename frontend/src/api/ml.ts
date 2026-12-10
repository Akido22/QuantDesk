import { apiRequest } from "./client";

export interface MLModelStatus {
  trained: boolean;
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

export interface MLTrainRequest {
  instrument_id: number;
  timeframe: string;
  horizon: number;
  threshold: number;
}

export interface MLTrainResult {
  status: string;
  model_path: string;
  instrument: { id: number; symbol: string };
  timeframe: string;
  horizon: number;
  rows: number;
  metrics: Record<string, number>;
  last_ts: string | null;
}

export function fetchMLModel(): Promise<MLModelStatus> {
  return apiRequest<MLModelStatus>("/ml/model");
}

export function trainMLModel(payload: MLTrainRequest): Promise<MLTrainResult> {
  return apiRequest<MLTrainResult>("/ml/train", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}
