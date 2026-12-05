import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import type { UseQueryResult } from "@tanstack/react-query";

import {
  acknowledgeSignal,
  fetchNotificationStatus,
  fetchSignals,
  fetchStrategies,
  runScreener,
} from "../api/signals";
import type {
  NotificationStatus,
  ScreenerResult,
  SignalFilters,
  SignalInfo,
  StrategyInfo,
} from "../api/signals";
import type { Timeframe } from "../api/market";

export function useStrategies(): UseQueryResult<StrategyInfo[]> {
  return useQuery<StrategyInfo[]>({
    queryKey: ["strategies"],
    queryFn: fetchStrategies,
    staleTime: 60_000,
  });
}

export function useSignals(filters: SignalFilters): UseQueryResult<SignalInfo[]> {
  return useQuery<SignalInfo[]>({
    queryKey: ["signals", filters.status ?? "", filters.strategyId ?? 0],
    queryFn: () => fetchSignals(filters),
    staleTime: 5_000,
  });
}

export function useNotificationStatus(): UseQueryResult<NotificationStatus> {
  return useQuery<NotificationStatus>({
    queryKey: ["notification-status"],
    queryFn: fetchNotificationStatus,
    staleTime: 60_000,
  });
}

export function useRunScreener() {
  const queryClient = useQueryClient();
  return useMutation<
    ScreenerResult,
    Error,
    { timeframe: Timeframe; strategies: string[] | null }
  >({
    mutationFn: ({ timeframe, strategies }) => runScreener(timeframe, strategies),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ["signals"] });
    },
  });
}

export function useAcknowledgeSignal() {
  const queryClient = useQueryClient();
  return useMutation<SignalInfo, Error, number>({
    mutationFn: acknowledgeSignal,
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ["signals"] });
    },
  });
}
