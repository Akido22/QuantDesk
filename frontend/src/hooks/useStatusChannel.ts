import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useCallback, useEffect, useRef, useState } from "react";

import { apiGetStatus, statusChannelUrl } from "../api/client";
import { parseStatusMessage } from "../api/types";
import type { StatusReport } from "../api/types";
import { useAuth } from "./useAuth";

export type WsConnectionState = "connecting" | "open" | "closed" | "error";

interface StatusChannel {
  connection: WsConnectionState;
  report: StatusReport | undefined;
  isLoading: boolean;
  refresh: () => void;
}

const STATUS_QUERY_KEY = ["status"] as const;

/**
 * Keeps the status report fresh: TanStack Query for the initial/failsafe REST
 * read, the WebSocket for push updates. Reconnects with exponential backoff and
 * stops as soon as the auth token disappears.
 */
export function useStatusChannel(): StatusChannel {
  const { token } = useAuth();
  const queryClient = useQueryClient();
  const [connection, setConnection] = useState<WsConnectionState>("connecting");
  const socketRef = useRef<WebSocket | null>(null);

  const query = useQuery<StatusReport>({
    queryKey: STATUS_QUERY_KEY,
    queryFn: apiGetStatus,
    enabled: token !== null,
    retry: 1,
    refetchOnWindowFocus: false,
    staleTime: 2_000,
  });

  useEffect(() => {
    if (token === null) {
      setConnection("closed");
      return;
    }

    let closedByUs = false;
    let attempt = 0;
    let retryTimer: number | undefined;

    const connect = (): void => {
      setConnection("connecting");
      const socket = new WebSocket(statusChannelUrl());
      socketRef.current = socket;

      socket.onopen = () => {
        attempt = 0;
        setConnection("open");
        // First frame authenticates the channel; the token never enters the URL.
        socket.send(JSON.stringify({ type: "auth", token }));
      };
      socket.onmessage = (event: MessageEvent<string>) => {
        const message = parseStatusMessage(event.data);
        if (message !== null) {
          queryClient.setQueryData(STATUS_QUERY_KEY, message.data);
        }
      };
      socket.onerror = () => {
        setConnection("error");
      };
      socket.onclose = () => {
        socketRef.current = null;
        setConnection("closed");
        if (closedByUs) {
          return;
        }
        attempt += 1;
        const delay = Math.min(1000 * 2 ** Math.min(attempt, 4), 15_000);
        retryTimer = window.setTimeout(connect, delay);
      };
    };

    connect();

    return () => {
      closedByUs = true;
      if (retryTimer !== undefined) {
        window.clearTimeout(retryTimer);
      }
      socketRef.current?.close();
      socketRef.current = null;
    };
  }, [token, queryClient]);

  const refresh = useCallback(() => {
    void query.refetch();
  }, [query]);

  return {
    connection,
    report: query.data,
    isLoading: query.isLoading,
    refresh,
  };
}
