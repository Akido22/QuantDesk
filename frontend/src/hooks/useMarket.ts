import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import type { UseQueryResult } from "@tanstack/react-query";

import {
  fetchBars,
  fetchInstrument,
  fetchInstruments,
  syncInstrument,
} from "../api/market";
import type { BarsResponse, InstrumentInfo, SyncResult, Timeframe } from "../api/market";

export const CHART_INDICATORS = "ema:20,bollinger:20:2,rsi:14";

export function useInstruments(timeframe: Timeframe) {
  return useQuery<InstrumentInfo[]>({
    queryKey: ["instruments", timeframe],
    queryFn: () => fetchInstruments(timeframe),
    staleTime: 10_000,
  });
}

export function useInstrument(instrumentId: number, timeframe: Timeframe) {
  return useQuery<InstrumentInfo>({
    queryKey: ["instrument", instrumentId, timeframe],
    queryFn: () => fetchInstrument(instrumentId, timeframe),
    enabled: Number.isFinite(instrumentId) && instrumentId > 0,
    staleTime: 10_000,
  });
}

export function useBars(
  instrumentId: number,
  timeframe: Timeframe,
  limit = 500,
): UseQueryResult<BarsResponse> {
  return useQuery<BarsResponse>({
    queryKey: ["bars", instrumentId, timeframe, limit],
    queryFn: () => fetchBars(instrumentId, timeframe, limit, CHART_INDICATORS),
    enabled: Number.isFinite(instrumentId) && instrumentId > 0,
    staleTime: 30_000,
  });
}

export function useSyncInstrument() {
  const queryClient = useQueryClient();
  return useMutation<SyncResult, Error, { instrumentId: number; timeframe: Timeframe }>({
    mutationFn: ({ instrumentId, timeframe }) => syncInstrument(instrumentId, timeframe),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ["instruments"] });
      void queryClient.invalidateQueries({ queryKey: ["instrument"] });
      void queryClient.invalidateQueries({ queryKey: ["bars"] });
    },
  });
}
