export type Role = "viewer" | "trader" | "admin";

export interface User {
  id: number;
  email: string;
  role: Role;
}

export interface TokenResponse {
  access_token: string;
  token_type: "bearer";
  expires_in: number;
  user: User;
}

export type ComponentState = "ok" | "degraded" | "down";
export type OverallState = ComponentState;

export interface ComponentStatus {
  name: string;
  status: ComponentState;
  detail: string | null;
}

/** Mirrors `app.services.status.StatusReport` and therefore the OpenAPI schema. */
export interface StatusReport {
  status: OverallState;
  version: string;
  env: string;
  ready: boolean;
  trading_mode: "paper" | "live";
  live_trading_enabled: boolean;
  server_time: string;
  uptime_seconds: number;
  schema_version: string | null;
  pending_migrations: number;
  components: ComponentStatus[];
}

export interface StatusMessage {
  type: "status";
  ts: string;
  data: StatusReport;
}

/** Narrow untrusted WS payloads without `any`. */
export function parseStatusMessage(raw: unknown): StatusMessage | null {
  if (typeof raw !== "string") {
    return null;
  }
  let parsed: unknown;
  try {
    parsed = JSON.parse(raw);
  } catch {
    return null;
  }
  if (typeof parsed !== "object" || parsed === null) {
    return null;
  }
  const candidate = parsed as { type?: unknown; data?: unknown };
  if (candidate.type !== "status" || typeof candidate.data !== "object" || candidate.data === null) {
    return null;
  }
  return parsed as StatusMessage;
}
