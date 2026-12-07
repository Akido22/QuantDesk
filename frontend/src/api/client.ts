import type { StatusReport, TokenResponse, User } from "./types";

const BASE_URL = "/api/v1";
const TOKEN_STORAGE_KEY = "quantdesk.access_token";

export class ApiError extends Error {
  readonly status: number;

  constructor(status: number, message: string) {
    super(message);
    this.name = "ApiError";
    this.status = status;
  }
}

export function getToken(): string | null {
  try {
    return window.localStorage.getItem(TOKEN_STORAGE_KEY);
  } catch {
    return null;
  }
}

export function setToken(token: string): void {
  try {
    window.localStorage.setItem(TOKEN_STORAGE_KEY, token);
  } catch {
    // Private mode: the session lives until reload.
  }
}

export function clearToken(): void {
  try {
    window.localStorage.removeItem(TOKEN_STORAGE_KEY);
  } catch {
    // Nothing to clean up.
  }
}

function readDetail(payload: unknown): string | null {
  if (typeof payload !== "object" || payload === null || !("detail" in payload)) {
    return null;
  }
  const detail = (payload as { detail: unknown }).detail;
  return typeof detail === "string" ? detail : null;
}

/** Authenticated JSON request; every market call goes through it. */
export async function apiRequest<T>(path: string, init: RequestInit = {}): Promise<T> {
  const headers = new Headers(init.headers);
  headers.set("Accept", "application/json");
  if (init.body !== undefined) {
    headers.set("Content-Type", "application/json");
  }
  const token = getToken();
  if (token !== null) {
    headers.set("Authorization", `Bearer ${token}`);
  }

  const response = await fetch(`${BASE_URL}${path}`, { ...init, headers });
  if (response.status === 204) {
    return undefined as T;
  }
  if (!response.ok) {
    let detail = `HTTP ${response.status}`;
    try {
      const payload: unknown = await response.json();
      detail = readDetail(payload) ?? detail;
    } catch {
      // Non-JSON error body keeps the status line.
    }
    throw new ApiError(response.status, detail);
  }
  return (await response.json()) as T;
}

/** Authenticated binary download (CSV export); links cannot carry the JWT. */
export async function apiDownload(path: string): Promise<Blob> {
  const headers = new Headers();
  const token = getToken();
  if (token !== null) {
    headers.set("Authorization", `Bearer ${token}`);
  }
  const response = await fetch(`${BASE_URL}${path}`, { headers });
  if (!response.ok) {
    throw new ApiError(response.status, `HTTP ${response.status}`);
  }
  return response.blob();
}

export async function apiLogin(email: string, password: string): Promise<TokenResponse> {
  return apiRequest<TokenResponse>("/auth/login", {
    method: "POST",
    body: JSON.stringify({ email, password }),
  });
}

export async function apiGetMe(): Promise<User> {
  return apiRequest<User>("/auth/me");
}

export async function apiGetStatus(): Promise<StatusReport> {
  return apiRequest<StatusReport>("/status");
}

/**
 * The WS handshake cannot carry an Authorization header, and a token in the query
 * string would leak into access logs. The token goes in the first auth frame.
 */
export function statusChannelUrl(): string {
  const url = new URL("/ws/status", window.location.origin);
  url.protocol = window.location.protocol === "https:" ? "wss:" : "ws:";
  return url.toString();
}
