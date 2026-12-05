import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import type { UseQueryResult } from "@tanstack/react-query";

import {
  fetchPaperAccount,
  fetchPaperOrders,
  fetchPaperPositions,
  fetchRiskLimits,
  placePaperOrder,
  updateRiskLimits,
} from "../api/paper";
import type {
  PaperAccount,
  PaperOrder,
  PaperOrderRequest,
  PaperPosition,
  RiskLimit,
} from "../api/paper";
import type { Timeframe } from "../api/market";

export function usePaperAccount(timeframe: Timeframe = "1h"): UseQueryResult<PaperAccount> {
  return useQuery<PaperAccount>({
    queryKey: ["paper", "account", timeframe],
    queryFn: () => fetchPaperAccount(timeframe),
    refetchInterval: 10_000,
  });
}

export function usePaperPositions(timeframe: Timeframe = "1h"): UseQueryResult<PaperPosition[]> {
  return useQuery<PaperPosition[]>({
    queryKey: ["paper", "positions", timeframe],
    queryFn: () => fetchPaperPositions(timeframe),
    refetchInterval: 10_000,
  });
}

export function usePaperOrders(limit = 100): UseQueryResult<PaperOrder[]> {
  return useQuery<PaperOrder[]>({
    queryKey: ["paper", "orders", limit],
    queryFn: () => fetchPaperOrders(limit),
    refetchInterval: 10_000,
  });
}

export function useRiskLimits(): UseQueryResult<RiskLimit[]> {
  return useQuery<RiskLimit[]>({
    queryKey: ["risk", "limits"],
    queryFn: fetchRiskLimits,
    staleTime: 30_000,
  });
}

export function usePlacePaperOrder() {
  const queryClient = useQueryClient();
  return useMutation<PaperOrder, Error, PaperOrderRequest>({
    mutationFn: placePaperOrder,
    onSettled: () => {
      void queryClient.invalidateQueries({ queryKey: ["paper"] });
    },
  });
}

export function useUpdateRiskLimits() {
  const queryClient = useQueryClient();
  return useMutation<RiskLimit[], Error, RiskLimit[]>({
    mutationFn: updateRiskLimits,
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ["risk", "limits"] });
    },
  });
}
