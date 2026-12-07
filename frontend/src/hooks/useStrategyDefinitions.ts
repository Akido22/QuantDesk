import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import type { UseQueryResult } from "@tanstack/react-query";

import {
  createStrategyDefinition,
  deleteStrategyDefinition,
  executeStrategyDefinition,
  fetchStrategyDefinitionSignals,
  fetchIndicatorCatalog,
  fetchStrategyDefinitions,
  scanStrategyDefinition,
} from "../api/strategyDefinitions";
import type {
  IndicatorInfo,
  StrategyDefinition,
  StrategyDefinitionCreate,
  StrategyExecution,
  StrategyScan,
  StrategySignalRecord,
} from "../api/strategyDefinitions";

export function useIndicatorCatalog(): UseQueryResult<IndicatorInfo[]> {
  return useQuery<IndicatorInfo[]>({
    queryKey: ["indicator-catalog"],
    queryFn: fetchIndicatorCatalog,
    staleTime: Infinity,
  });
}

export function useStrategyDefinitions(): UseQueryResult<StrategyDefinition[]> {
  return useQuery<StrategyDefinition[]>({
    queryKey: ["strategy-definitions"],
    queryFn: fetchStrategyDefinitions,
    staleTime: 5_000,
  });
}

export function useCreateStrategyDefinition() {
  const queryClient = useQueryClient();
  return useMutation<StrategyDefinition, Error, StrategyDefinitionCreate>({
    mutationFn: createStrategyDefinition,
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ["strategy-definitions"] });
    },
  });
}

export function useDeleteStrategyDefinition() {
  const queryClient = useQueryClient();
  return useMutation<void, Error, number>({
    mutationFn: deleteStrategyDefinition,
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ["strategy-definitions"] });
    },
  });
}

export function useScanStrategyDefinition() {
  return useMutation<StrategyScan, Error, number>({
    mutationFn: scanStrategyDefinition,
  });
}

export function useExecuteStrategyDefinition() {
  const queryClient = useQueryClient();
  return useMutation<
    StrategyExecution,
    Error,
    { id: number; qty: number }
  >({
    mutationFn: ({ id, qty }) => executeStrategyDefinition(id, qty),
    onSuccess: (_result, variables) => {
      void queryClient.invalidateQueries({
        queryKey: ["strategy-definition-signals", variables.id],
      });
    },
  });
}

export function useStrategyDefinitionSignals(
  id: number,
): UseQueryResult<StrategySignalRecord[]> {
  return useQuery<StrategySignalRecord[]>({
    queryKey: ["strategy-definition-signals", id],
    queryFn: () => fetchStrategyDefinitionSignals(id),
    staleTime: 5_000,
  });
}
