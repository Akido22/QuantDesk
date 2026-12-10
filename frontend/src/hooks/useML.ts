import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import {
  activateMLModel,
  deleteMLModel,
  fetchMLModel,
  fetchMLModels,
  pruneMLModels,
  trainMLModel,
  walkForwardML,
} from "../api/ml";
import type {
  MLModelRecord,
  MLModelStatus,
  MLPruneResult,
  MLTrainRequest,
  MLTrainResult,
  MLWalkForwardRequest,
  MLWalkForwardResult,
} from "../api/ml";

const MODELS_KEY = ["ml", "models"] as const;

export function useMLModel(instrumentId?: number, timeframe?: string) {
  return useQuery<MLModelStatus>({
    queryKey: ["ml", "model", instrumentId ?? null, timeframe ?? null],
    queryFn: () => fetchMLModel(instrumentId, timeframe),
    staleTime: 10_000,
    refetchOnWindowFocus: false,
  });
}

export function useMLModels() {
  return useQuery<MLModelRecord[]>({
    queryKey: MODELS_KEY,
    queryFn: fetchMLModels,
    staleTime: 10_000,
    refetchOnWindowFocus: false,
  });
}

function invalidate(queryClient: ReturnType<typeof useQueryClient>): void {
  void queryClient.invalidateQueries({ queryKey: ["ml"] });
  void queryClient.invalidateQueries({ queryKey: ["strategies"] });
}

export function useTrainML() {
  const queryClient = useQueryClient();
  return useMutation<MLTrainResult, Error, MLTrainRequest>({
    mutationFn: trainMLModel,
    onSuccess: () => {
      invalidate(queryClient);
    },
  });
}

export function useActivateML() {
  const queryClient = useQueryClient();
  return useMutation<MLModelRecord, Error, number>({
    mutationFn: activateMLModel,
    onSuccess: () => {
      invalidate(queryClient);
    },
  });
}
export function useDeleteML() {
  const queryClient = useQueryClient();
  return useMutation<MLModelRecord, Error, number>({
    mutationFn: deleteMLModel,
    onSuccess: () => {
      invalidate(queryClient);
    },
  });
}
export function useWalkForwardML() {
  return useMutation<MLWalkForwardResult, Error, MLWalkForwardRequest>({
    mutationFn: walkForwardML,
  });
}

export function usePruneML() {
  const queryClient = useQueryClient();
  return useMutation<MLPruneResult, Error, number>({
    mutationFn: pruneMLModels,
    onSuccess: () => {
      invalidate(queryClient);
    },
  });
}
