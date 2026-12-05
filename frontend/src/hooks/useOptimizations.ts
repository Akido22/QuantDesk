import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import type { UseQueryResult } from "@tanstack/react-query";

import {
  cancelOptimization,
  createOptimization,
  downloadOptimizationTrials,
  fetchOptimizationJob,
  fetchOptimizationJobs,
  fetchOptimizationReport,
} from "../api/optimizations";
import type {
  OptimizationJob,
  OptimizationReport,
  OptimizationRequest,
} from "../api/optimizations";

const RUNNING = new Set(["queued", "running"]);

export function useOptimizationJobs(limit = 50): UseQueryResult<OptimizationJob[]> {
  return useQuery<OptimizationJob[]>({
    queryKey: ["optimizations", limit],
    queryFn: () => fetchOptimizationJobs(limit),
    refetchInterval: (query) => {
      const data = query.state.data;
      return data?.some((job) => RUNNING.has(job.status)) ? 2_000 : false;
    },
  });
}

export function useOptimizationJob(jobId: number): UseQueryResult<OptimizationJob> {
  return useQuery<OptimizationJob>({
    queryKey: ["optimization", jobId],
    queryFn: () => fetchOptimizationJob(jobId),
    enabled: Number.isFinite(jobId) && jobId > 0,
    refetchInterval: (query) => (RUNNING.has(query.state.data?.status ?? "") ? 1_000 : false),
  });
}

export function useOptimizationReport(jobId: number): UseQueryResult<OptimizationReport> {
  return useQuery<OptimizationReport>({
    queryKey: ["optimization-report", jobId],
    queryFn: () => fetchOptimizationReport(jobId),
    enabled: Number.isFinite(jobId) && jobId > 0,
    staleTime: 30_000,
  });
}

export function useCreateOptimization() {
  const queryClient = useQueryClient();
  return useMutation<{ job_id: number; status: string }, Error, OptimizationRequest>({
    mutationFn: createOptimization,
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ["optimizations"] });
    },
  });
}

export function useCancelOptimization() {
  const queryClient = useQueryClient();
  return useMutation<{ job_id: number; cancelled: boolean; status: string }, Error, number>({
    mutationFn: cancelOptimization,
    onSuccess: (result) => {
      void queryClient.invalidateQueries({ queryKey: ["optimization", result.job_id] });
      void queryClient.invalidateQueries({ queryKey: ["optimizations"] });
    },
  });
}

export function useDownloadOptimizationTrials() {
  return useMutation<Blob, Error, number>({ mutationFn: downloadOptimizationTrials });
}
