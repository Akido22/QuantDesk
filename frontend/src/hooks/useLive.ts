import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import type { UseQueryResult } from "@tanstack/react-query";

import {
  armLive,
  disableLive,
  enableLive,
  fetchLiveBalance,
  fetchLiveOrders,
  fetchLivePositions,
  fetchLiveReadiness,
  fetchLiveStatus,
  killSwitch,
  placeLiveOrder,
  reconcileLive,
  runPreflight,
} from "../api/live";
import type {
  LiveBalance,
  LiveOrder,
  LiveOrderRequest,
  LivePosition,
  LiveReadiness,
  LiveStatus,
  PreflightResult,
} from "../api/live";

export function useLiveStatus(): UseQueryResult<LiveStatus> {
  return useQuery<LiveStatus>({
    queryKey: ["live", "status"],
    queryFn: fetchLiveStatus,
    refetchInterval: 5_000,
  });
}

export function useLiveBalance(enabled: boolean): UseQueryResult<LiveBalance> {
  return useQuery<LiveBalance>({
    queryKey: ["live", "balance"],
    queryFn: fetchLiveBalance,
    enabled,
    refetchInterval: 10_000,
  });
}

export function useLivePositions(enabled: boolean): UseQueryResult<LivePosition[]> {
  return useQuery<LivePosition[]>({
    queryKey: ["live", "positions"],
    queryFn: fetchLivePositions,
    enabled,
    refetchInterval: 10_000,
  });
}

export function useLiveOrders(enabled: boolean): UseQueryResult<LiveOrder[]> {
  return useQuery<LiveOrder[]>({
    queryKey: ["live", "orders"],
    queryFn: fetchLiveOrders,
    enabled,
    refetchInterval: 10_000,
  });
}

export function usePreflight() {
  return useMutation<PreflightResult, Error, void>({ mutationFn: runPreflight });
}

export function useArmLive() {
  return useMutation<{ token: string; expires_in: number }, Error, string>({
    mutationFn: (nonce: string) => armLive(nonce),
  });
}

export function useEnableLive() {
  const queryClient = useQueryClient();
  return useMutation<LiveStatus, Error, { token: string; confirm: string }>({
    mutationFn: ({ token, confirm }) => enableLive(token, confirm),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ["live"] });
    },
  });
}

export function useDisableLive() {
  const queryClient = useQueryClient();
  return useMutation<LiveStatus, Error, void>({
    mutationFn: disableLive,
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ["live"] });
    },
  });
}

export function useKillSwitch() {
  const queryClient = useQueryClient();
  return useMutation<{ cancelled: number; failed: string[]; flattened: number }, Error, boolean>({
    mutationFn: (flatten: boolean) => killSwitch(flatten),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ["live"] });
    },
  });
}

export function useReconcileLive() {
  const queryClient = useQueryClient();
  return useMutation<{ checked: number; updated: number; missing: string[] }, Error, void>({
    mutationFn: reconcileLive,
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ["live"] });
    },
  });
}

export function usePlaceLiveOrder() {
  const queryClient = useQueryClient();
  return useMutation<LiveOrder, Error, LiveOrderRequest>({
    mutationFn: placeLiveOrder,
    onSettled: () => {
      void queryClient.invalidateQueries({ queryKey: ["live"] });
    },
  });
}
export function useLiveReadiness(): UseQueryResult<LiveReadiness> {
  return useQuery<LiveReadiness>({
    queryKey: ["live", "readiness"],
    queryFn: fetchLiveReadiness,
    refetchInterval: 15_000,
  });
}
