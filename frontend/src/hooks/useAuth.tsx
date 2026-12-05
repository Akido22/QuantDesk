import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { createContext, useCallback, useContext, useEffect, useMemo, useState } from "react";
import type { ReactNode } from "react";

import { ApiError, apiGetMe, apiLogin, clearToken, getToken, setToken } from "../api/client";
import type { User } from "../api/types";

export type AuthStatus = "loading" | "authenticated" | "anonymous";

interface AuthContextValue {
  status: AuthStatus;
  user: User | null;
  token: string | null;
  isSubmitting: boolean;
  login: (email: string, password: string) => Promise<void>;
  logout: () => void;
}

const AuthContext = createContext<AuthContextValue | null>(null);

interface Credentials {
  email: string;
  password: string;
}

export function AuthProvider({ children }: { children: ReactNode }) {
  const queryClient = useQueryClient();
  const [token, setTokenState] = useState<string | null>(() => getToken());

  const logout = useCallback(() => {
    clearToken();
    setTokenState(null);
    queryClient.clear();
  }, [queryClient]);

  const meQuery = useQuery({
    queryKey: ["auth", "me", token],
    queryFn: apiGetMe,
    enabled: token !== null,
    retry: false,
    staleTime: 60_000,
  });

  const loginMutation = useMutation({
    mutationFn: (credentials: Credentials) => apiLogin(credentials.email, credentials.password),
  });

  const login = useCallback(
    async (email: string, password: string): Promise<void> => {
      const result = await loginMutation.mutateAsync({ email, password });
      setToken(result.access_token);
      queryClient.setQueryData(["auth", "me", result.access_token], result.user);
      setTokenState(result.access_token);
    },
    [loginMutation, queryClient],
  );

  useEffect(() => {
    if (meQuery.error instanceof ApiError && meQuery.error.status === 401) {
      logout();
    }
  }, [meQuery.error, logout]);

  let status: AuthStatus;
  if (token === null) {
    status = "anonymous";
  } else if (meQuery.data !== undefined) {
    status = "authenticated";
  } else if (meQuery.isError) {
    status = "anonymous";
  } else {
    status = "loading";
  }

  const value = useMemo<AuthContextValue>(
    () => ({
      status,
      user: meQuery.data ?? null,
      token,
      isSubmitting: loginMutation.isPending,
      login,
      logout,
    }),
    [status, meQuery.data, token, loginMutation.isPending, login, logout],
  );

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth(): AuthContextValue {
  const value = useContext(AuthContext);
  if (value === null) {
    throw new Error("useAuth must be used inside AuthProvider");
  }
  return value;
}
