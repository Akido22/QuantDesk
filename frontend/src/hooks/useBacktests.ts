import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import type { UseQueryResult } from "@tanstack/react-query";

import {
  downloadTradesCsv,
  fetchBacktestComparison,
  fetchComparisonEquity,
  fetchBacktestReport,
  fetchBacktestRuns,
  runBacktest,
} from "../api/backtests";
import type {
  BacktestListItem,
  BacktestReport,
  BacktestRequest,
  BacktestRun,
  ComparisonEquity,
} from "../api/backtests";

export function useBacktestRuns(limit = 50): UseQueryResult<BacktestListItem[]> {
  return useQuery<BacktestListItem[]>({
    queryKey: ["backtests", limit],
    queryFn: () => fetchBacktestRuns(limit),
    staleTime: 5_000,
  });
}

export function useBacktestReport(runId: number): UseQueryResult<BacktestReport> {
  return useQuery<BacktestReport>({
    queryKey: ["backtest-report", runId],
    queryFn: () => fetchBacktestReport(runId),
    enabled: Number.isFinite(runId) && runId > 0,
    staleTime: 60_000,
  });
}

export function useBacktestComparison(ids: number[]): UseQueryResult<BacktestListItem[]> {
  return useQuery<BacktestListItem[]>({
    queryKey: ["backtest-compare", ids.join(",")],
    queryFn: () => fetchBacktestComparison(ids),
    enabled: ids.length >= 2,
    staleTime: 60_000,
  });
}

export function useRunBacktest() {
  const queryClient = useQueryClient();
  return useMutation<BacktestRun, Error, BacktestRequest>({
    mutationFn: runBacktest,
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ["backtests"] });
    },
  });
}

export function useDownloadTrades() {
  return useMutation<Blob, Error, number>({ mutationFn: downloadTradesCsv });
}


export function useComparisonEquity(ids: number[]): UseQueryResult<ComparisonEquity[]> {
  return useQuery<ComparisonEquity[]>({
    queryKey: ["backtest-equity", ids.join(",")],
    queryFn: () => fetchComparisonEquity(ids),
    enabled: ids.length >= 2,
    staleTime: 60_000,
  });
}
