import { afterEach, describe, expect, it, vi } from "vitest";
import { api, ApiError, getAccessToken, query, setAccessToken, setSessionUser } from "./client";

function json(status: number, body: unknown): Response {
  return new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });
}

afterEach(() => {
  vi.unstubAllGlobals();
  setAccessToken(null);
  setSessionUser(null);
});

describe("api client", () => {
  it("maps the standard error shape", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async () => json(422, { code: "VALIDATION_ERROR", message: "Some fields need attention", request_id: "r1", field_errors: [{ field: "description", message: "too short" }] })),
    );
    const error = await api("/api/v1/public/reports", { body: {} }).catch((e: unknown) => e);
    expect(error).toBeInstanceOf(ApiError);
    expect((error as ApiError).code).toBe("VALIDATION_ERROR");
    expect((error as ApiError).fieldErrors[0]?.field).toBe("description");
    expect((error as ApiError).requestId).toBe("r1");
  });

  it("never sends the staff token to public endpoints", async () => {
    setAccessToken("secret-token");
    const fetchMock = vi.fn(async () => json(200, {}));
    vi.stubGlobal("fetch", fetchMock);
    await api("/api/v1/public/config");
    const init = fetchMock.mock.calls[0] as unknown as [string, RequestInit];
    expect((init[1].headers as Record<string, string>).Authorization).toBeUndefined();
  });

  it("refreshes once on 401 and retries with the new token", async () => {
    setAccessToken("expired");
    const fetchMock = vi
      .fn()
      .mockResolvedValueOnce(json(401, { code: "UNAUTHENTICATED", message: "expired" }))
      .mockResolvedValueOnce(json(200, { access_token: "fresh" }))
      .mockResolvedValueOnce(json(200, { ok: true }));
    vi.stubGlobal("fetch", fetchMock);
    const result = await api<{ ok: boolean }>("/api/v1/staff/reports");
    expect(result.ok).toBe(true);
    expect(fetchMock.mock.calls[1]?.[0]).toBe("/api/v1/auth/refresh");
    expect((fetchMock.mock.calls[1]?.[1] as RequestInit).headers).toEqual({ "X-RoadWatch-CSRF": "1" });
    expect(((fetchMock.mock.calls[2]?.[1] as RequestInit).headers as Record<string, string>).Authorization).toBe("Bearer fresh");
    expect(getAccessToken()).toBe("fresh");
  });

  it("does not retry under a different account after another tab signs in", async () => {
    setSessionUser("user-a");
    setAccessToken("expired");
    const fetchMock = vi
      .fn()
      .mockResolvedValueOnce(json(401, { code: "UNAUTHENTICATED", message: "expired" }))
      .mockResolvedValueOnce(json(200, { access_token: "other", user: { id: "user-b" } }));
    vi.stubGlobal("fetch", fetchMock);
    const error = await api("/api/v1/staff/reports").catch((e: unknown) => e);
    expect((error as ApiError).status).toBe(401);
    expect(fetchMock).toHaveBeenCalledTimes(2);
    expect(getAccessToken()).toBeNull();
    fetchMock
      .mockResolvedValueOnce(json(401, { code: "UNAUTHENTICATED", message: "expired" }))
      .mockResolvedValueOnce(json(200, { access_token: "other2", user: { id: "user-b" } }));
    const late = await api("/api/v1/staff/reports").catch((e: unknown) => e);
    expect((late as ApiError).status).toBe(401);
    expect(fetchMock).toHaveBeenCalledTimes(4);
    expect(getAccessToken()).toBeNull();
  });

  it("builds query strings without empty values", () => {
    expect(query({ a: "1", b: "", c: null, d: undefined, e: 0 })).toBe("?a=1&e=0");
    expect(query({})).toBe("");
  });
});
