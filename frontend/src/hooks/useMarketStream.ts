import { useQueryClient } from "@tanstack/react-query";
import { useEffect } from "react";

import { statusChannelUrl } from "../api/client";
import { useAuth } from "./useAuth";

/**
 * Listens to the authenticated status socket for `bar` events and invalidates
 * market queries so charts/scan pick up a closed realtime candle immediately.
 */
export function useMarketStream(): void {
  const { token } = useAuth();
  const queryClient = useQueryClient();

  useEffect(() => {
    if (token === null) {
      return;
    }
    let closedByUs = false;
    let attempt = 0;
    let retryTimer: number | undefined;
    let socket: WebSocket | null = null;

    const connect = (): void => {
      socket = new WebSocket(statusChannelUrl());
      socket.onopen = () => {
        attempt = 0;
        socket?.send(JSON.stringify({ type: "auth", token }));
      };
      socket.onmessage = (event: MessageEvent<string>) => {
        try {
          const message: unknown = JSON.parse(event.data);
          if (
            typeof message === "object" &&
            message !== null &&
            (message as { type?: string }).type === "bar"
          ) {
            void queryClient.invalidateQueries({ queryKey: ["bars"] });
            void queryClient.invalidateQueries({ queryKey: ["instrument"] });
            void queryClient.invalidateQueries({ queryKey: ["instruments"] });
          }
        } catch {
          // Status frames are handled by useStatusChannel.
        }
      };
      socket.onclose = () => {
        socket = null;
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
      socket?.close();
    };
  }, [token, queryClient]);
}
