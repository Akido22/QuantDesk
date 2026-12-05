import { beforeEach, describe, expect, it, vi } from "vitest";

import {
  ApiError,
  apiDownload,
  apiRequest,
  clearToken,
  getToken,
  setToken,
} from "./client";

const fetchMock = vi.fn();

function jsonResponse(status: number, payload: unknown): unknown {
  return {
    ok: status >= 200 && status < 300,
    status,
    json: () => Promise.resolve(payload),
    blob: () => Promise.resolve(new Blob(["csv"])),
  };
}

describe("apiRequest", () => {
  beforeEach(() => {
    window.localStorage.clear();
    fetchMock.mockReset();
    vi.stubGlobal("fetch", fetchMock);
  });

  it("sends the bearer token and returns parsed JSON", async () => {
    setToken("tok-1");
    fetchMock.mockResolvedValue(jsonResponse(200, [{ id: 1 }]));

    await expect(apiRequest("/instruments")).resolves.toEqual([{ id: 1 }]);

    const [url, init] = fetchMock.mock.calls[0] as [string, RequestInit];
    const headers = init.headers as Headers;
    expect(url).toBe("/api/v1/instruments");
    expect(headers.get("Authorization")).toBe("Bearer tok-1");
    expect(headers.get("Accept")).toBe("application/json");
  });

  it("does not send Authorization without a token", async () => {
    fetchMock.mockResolvedValue(jsonResponse(200, {}));
    await apiRequest("/healthz");
    const init = fetchMock.mock.calls[0][1] as RequestInit;
    expect((init.headers as Headers).get("Authorization")).toBeNull();
  });

  it("wraps a JSON detail in ApiError", async () => {
    fetchMock.mockResolvedValue(jsonResponse(409, { detail: "risk limit blocked" }));
    await expect(apiRequest("/paper/orders")).rejects.toMatchObject({
      name: "ApiError",
      status: 409,
      message: "risk limit blocked",
    });
  });

  it("falls back to the HTTP status for a non-JSON error", async () => {
    fetchMock.mockResolvedValue({
      ok: false,
      status: 500,
      json: () => Promise.reject(new Error("not json")),
    });
    await expect(apiRequest("/x")).rejects.toEqual(new ApiError(500, "HTTP 500"));
  });
});

describe("token storage", () => {
  beforeEach(() => {
    window.localStorage.clear();
  });

  it("stores, reads and clears the token", () => {
    expect(getToken()).toBeNull();
    setToken("abc");
    expect(getToken()).toBe("abc");
    clearToken();
    expect(getToken()).toBeNull();
  });
});

describe("apiDownload", () => {
  beforeEach(() => {
    window.localStorage.clear();
    fetchMock.mockReset();
    vi.stubGlobal("fetch", fetchMock);
  });

  it("returns a blob and sends the token", async () => {
    setToken("tok-2");
    fetchMock.mockResolvedValue(jsonResponse(200, null));
    const blob = await apiDownload("/backtests/1/export.csv");
    expect(blob).toBeInstanceOf(Blob);
    const init = fetchMock.mock.calls[0][1] as RequestInit;
    expect((init.headers as Headers).get("Authorization")).toBe("Bearer tok-2");
  });

  it("throws ApiError on a failed download", async () => {
    fetchMock.mockResolvedValue({ ok: false, status: 404 });
    await expect(apiDownload("/x")).rejects.toMatchObject({ status: 404 });
  });
});
