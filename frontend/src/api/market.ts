import { apiRequest } from "./client";

export type Timeframe = "1m" | "5m" | "15m" | "30m" | "1h" | "4h" | "1d" | "1w" | "1M";

export type IndicatorValue = (number | null)[] | Record<string, (number | null)[]>;

export interface DepthInfo {
  bars: number;
  first_ts: string | null;
  last_ts: string | null;
  sources: number;
}

export interface SourceCapabilities {
  timeframes: string[];
  realtime: boolean;
  delayed: boolean;
  trade: boolean;
  history_from: Record<string, string>;
}

export interface SourceInfo {
  provider: string;
  provider_symbol: string;
  priority: number;
  is_primary: boolean;
  history_from: string | null;
  capabilities: SourceCapabilities;
  implemented: boolean;
}

export interface IngestInfo {
  provider: string;
  status: string;
  rows_written: number;
  started_at: string | null;
  finished_at: string | null;
}

export interface InstrumentInfo {
  id: number;
  symbol: string;
  asset_class: string;
  base_ccy: string;
  quote_ccy: string;
  supports_live: boolean;
  timeframes: string[];
  sources: SourceInfo[];
  depth: DepthInfo;
  missing_percent: number;
  source: string | null;
  is_delayed: boolean;
  volume_unit: string | null;
  last_ingest: IngestInfo | null;
}

export interface BarPoint {
  ts: string;
  open: number;
  high: number;
  low: number;
  close: number;
  volume: number | null;
  is_closed: boolean;
}

export interface BarsResponse {
  instrument_id: number;
  symbol: string;
  timeframe: Timeframe;
  source: string | null;
  is_delayed: boolean;
  volume_unit: string | null;
  depth: DepthInfo;
  missing_percent: number;
  bars: BarPoint[];
  indicators: Record<string, IndicatorValue>;
}

export interface SyncResult {
  instrument_id: number;
  symbol: string;
  timeframe: Timeframe;
  provider: string;
  status: string;
  fallback: boolean;
  rows_written: number;
  first_ts: string | null;
  last_ts: string | null;
  conflicts: number;
  max_conflict_pct: number;
  source: string;
}

export function isLineIndicator(value: IndicatorValue): value is (number | null)[] {
  return Array.isArray(value);
}

export function fetchInstruments(timeframe: Timeframe): Promise<InstrumentInfo[]> {
  return apiRequest<InstrumentInfo[]>(`/instruments?timeframe=${timeframe}`);
}

export function fetchInstrument(instrumentId: number, timeframe: Timeframe): Promise<InstrumentInfo> {
  return apiRequest<InstrumentInfo>(`/instruments/${instrumentId}?timeframe=${timeframe}`);
}

export function fetchBars(
  instrumentId: number,
  timeframe: Timeframe,
  limit: number,
  indicators: string,
): Promise<BarsResponse> {
  const params = new URLSearchParams({
    timeframe,
    limit: String(limit),
    indicators,
  });
  return apiRequest<BarsResponse>(`/instruments/${instrumentId}/bars?${params.toString()}`);
}

export function syncInstrument(
  instrumentId: number,
  timeframe: Timeframe,
  days = 30,
): Promise<SyncResult> {
  return apiRequest<SyncResult>(`/instruments/${instrumentId}/sync`, {
    method: "POST",
    body: JSON.stringify({ timeframe, days }),
  });
}
