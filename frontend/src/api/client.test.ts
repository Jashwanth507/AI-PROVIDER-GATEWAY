import { apiRequest, setAuthToken, setRefreshHandler } from "@/api/client";
import { ApiError } from "@/api/errors";

interface FakeResponseInit {
  status?: number;
  body?: unknown;
  headers?: Record<string, string>;
}

function fakeResponse({ status = 200, body, headers = {} }: FakeResponseInit): Response {
  const lower: Record<string, string> = {};
  for (const [key, value] of Object.entries(headers)) lower[key.toLowerCase()] = value;
  const text =
    body === undefined ? "" : typeof body === "string" ? body : JSON.stringify(body);
  return {
    ok: status >= 200 && status < 300,
    status,
    headers: { get: (name: string) => lower[name.toLowerCase()] ?? null },
    text: async () => text,
  } as unknown as Response;
}

const fetchMock = vi.fn();

beforeEach(() => {
  fetchMock.mockReset();
  vi.stubGlobal("fetch", fetchMock);
});

afterEach(() => {
  setAuthToken(null);
  vi.unstubAllGlobals();
});

describe("apiRequest", () => {
  it("sends the bearer token and an x-request-id header", async () => {
    setAuthToken("test-token");
    fetchMock.mockResolvedValue(fakeResponse({ body: { ok: true } }));

    const result = await apiRequest<{ ok: boolean }>("/v1/models");

    expect(result).toEqual({ ok: true });
    const [url, init] = fetchMock.mock.calls[0] as [string, RequestInit];
    expect(url).toBe("http://127.0.0.1:8000/v1/models");
    const headers = init.headers as Record<string, string>;
    expect(headers.Authorization).toBe("Bearer test-token");
    expect(headers["x-request-id"]).toMatch(/^fe-/);
  });

  it("omits Authorization when no token is set", async () => {
    fetchMock.mockResolvedValue(fakeResponse({ body: [] }));
    await apiRequest("/v1/models");
    const [, init] = fetchMock.mock.calls[0] as [string, RequestInit];
    expect((init.headers as Record<string, string>).Authorization).toBeUndefined();
  });

  it("serializes JSON bodies and sets Content-Type", async () => {
    fetchMock.mockResolvedValue(fakeResponse({ body: { id: "1" } }));
    await apiRequest("/auth/login", { method: "POST", body: { email: "a@b.c" } });
    const [, init] = fetchMock.mock.calls[0] as [string, RequestInit];
    expect(init.method).toBe("POST");
    expect(init.body).toBe(JSON.stringify({ email: "a@b.c" }));
    expect((init.headers as Record<string, string>)["Content-Type"]).toBe("application/json");
  });

  it("throws ApiError with the envelope message and request id", async () => {
    fetchMock.mockResolvedValue(
      fakeResponse({
        status: 401,
        body: { error: { message: "bad key", code: "invalid_api_key" }, request_id: "gw_abc" },
      }),
    );
    const error = await apiRequest("/v1/models").catch((e: unknown) => e);
    expect(error).toBeInstanceOf(ApiError);
    const apiError = error as ApiError;
    expect(apiError.status).toBe(401);
    expect(apiError.message).toBe("bad key");
    expect(apiError.code).toBe("invalid_api_key");
    expect(apiError.requestId).toBe("gw_abc");
  });

  it("reads retry-after on 429", async () => {
    fetchMock.mockResolvedValue(
      fakeResponse({ status: 429, body: { detail: "Rate limit exceeded" }, headers: { "Retry-After": "7" } }),
    );
    const error = (await apiRequest("/v1/models").catch((e: unknown) => e)) as ApiError;
    expect(error.retryAfterSeconds).toBe(7);
    expect(error.message).toBe("Rate limit exceeded");
  });

  it("falls back to the response header request id", async () => {
    fetchMock.mockResolvedValue(
      fakeResponse({ status: 500, body: {}, headers: { "x-request-id": "gw_header" } }),
    );
    const error = (await apiRequest("/v1/models").catch((e: unknown) => e)) as ApiError;
    expect(error.requestId).toBe("gw_header");
  });

  it("returns undefined for 204", async () => {
    fetchMock.mockResolvedValue(fakeResponse({ status: 204 }));
    await expect(apiRequest("/v1/wallet/topups/1")).resolves.toBeUndefined();
  });

  it("wraps network failures as status 0", async () => {
    fetchMock.mockRejectedValue(new TypeError("Failed to fetch"));
    const error = (await apiRequest("/v1/models").catch((e: unknown) => e)) as ApiError;
    expect(error).toBeInstanceOf(ApiError);
    expect(error.status).toBe(0);
  });

  it("rethrows aborts untouched", async () => {
    fetchMock.mockRejectedValue(new DOMException("aborted", "AbortError"));
    await expect(apiRequest("/v1/models")).rejects.toMatchObject({ name: "AbortError" });
  });
});

describe("refresh flow", () => {
  it("refreshes once and retries the original request with the new token", async () => {
    const handler = vi.fn().mockResolvedValue("new-token");
    setRefreshHandler(handler);
    fetchMock
      .mockResolvedValueOnce(fakeResponse({ status: 401, body: { detail: "expired" } }))
      .mockResolvedValueOnce(fakeResponse({ body: { ok: true } }));

    const result = await apiRequest<{ ok: boolean }>("/v1/models");

    expect(result).toEqual({ ok: true });
    expect(handler).toHaveBeenCalledTimes(1);
    const retryInit = fetchMock.mock.calls[1][1] as RequestInit;
    expect((retryInit.headers as Record<string, string>).Authorization).toBe("Bearer new-token");
    setRefreshHandler(null);
  });

  it("deduplicates concurrent refreshes (single-flight)", async () => {
    // The refresh stays pending briefly so both 401s join the same operation.
    const handler = vi.fn(async () => {
      await new Promise((resolve) => setTimeout(resolve, 10));
      return "shared-token";
    });
    setRefreshHandler(handler);
    fetchMock.mockResolvedValue(fakeResponse({ status: 401, body: {} }));

    const first = apiRequest("/v1/models").catch(() => null);
    const second = apiRequest("/v1/usage").catch(() => null);
    await Promise.all([first, second]);

    expect(handler).toHaveBeenCalledTimes(1);
    setRefreshHandler(null);
  });

  it("never refreshes for auth endpoints (no loops)", async () => {
    const handler = vi.fn().mockResolvedValue("new-token");
    setRefreshHandler(handler);
    fetchMock.mockResolvedValue(fakeResponse({ status: 401, body: { detail: "bad" } }));

    await expect(apiRequest("/auth/login", { method: "POST", body: {} })).rejects.toBeTruthy();
    expect(handler).not.toHaveBeenCalled();
    setRefreshHandler(null);
  });

  it("marks a dropped connection as network_error", async () => {
    fetchMock.mockRejectedValue(new TypeError("Failed to fetch"));
    await expect(apiRequest("/auth/register", { method: "POST", body: {} })).rejects.toMatchObject({
      status: 0,
      code: "network_error",
    });
  });

  it("aborts after timeoutMs and reports code timeout", async () => {
    vi.useFakeTimers();
    try {
      fetchMock.mockImplementation(
        (_url: string, init: RequestInit) =>
          new Promise((_resolve, reject) => {
            init.signal?.addEventListener("abort", () =>
              reject(new DOMException("Aborted", "AbortError")),
            );
          }),
      );
      const pending = apiRequest("/auth/register", { method: "POST", body: {}, timeoutMs: 1000 });
      const assertion = expect(pending).rejects.toMatchObject({ status: 0, code: "timeout" });
      await vi.advanceTimersByTimeAsync(1000);
      await assertion;
      expect(fetchMock).toHaveBeenCalledTimes(1);
    } finally {
      vi.useRealTimers();
    }
  });

  it("still rethrows a caller abort as AbortError when a timeout is set", async () => {
    const controller = new AbortController();
    fetchMock.mockImplementation(
      (_url: string, init: RequestInit) =>
        new Promise((_resolve, reject) => {
          init.signal?.addEventListener("abort", () =>
            reject(new DOMException("Aborted", "AbortError")),
          );
        }),
    );
    const pending = apiRequest("/x", { signal: controller.signal, timeoutMs: 60_000 });
    controller.abort();
    await expect(pending).rejects.toMatchObject({ name: "AbortError" });
  });

  it("carries the validation param from the error envelope", async () => {
    fetchMock.mockResolvedValue(
      fakeResponse({
        status: 422,
        body: { error: { message: "Password too weak", code: "invalid_request", param: "password" } },
      }),
    );
    await expect(apiRequest("/auth/register", { method: "POST", body: {} })).rejects.toMatchObject({
      status: 422,
      param: "password",
    });
  });
});

