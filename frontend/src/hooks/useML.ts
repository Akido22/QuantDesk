import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { fetchMLModel, trainMLModel } from "../api/ml";
import type { MLModelStatus, MLTrainRequest, MLTrainResult } from "../api/ml";

const MODEL_KEY = ["ml", "model"] as const;

export function useMLModel() {
  return useQuery<MLModelStatus>({
    queryKey: MODEL_KEY,
    queryFn: fetchMLModel,
    staleTime: 10_000,
    refetchOnWindowFocus: false,
  });
}

export function useTrainML() {
  const queryClient = useQueryClient();
  return useMutation<MLTrainResult, Error, MLTrainRequest>({
    mutationFn: trainMLModel,
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: MODEL_KEY });
      void queryClient.invalidateQueries({ queryKey: ["strategies"] });
    },
  });
}
