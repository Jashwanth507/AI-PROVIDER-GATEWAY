import { ApiError, mapApiError } from "@/api/errors";

describe("mapApiError", () => {
  it("maps 401 to a logout action", () => {
    const mapped = mapApiError(new ApiError("nope", { status: 401, requestId: "gw_1" }));
    expect(mapped.action).toBe("logout");
    expect(mapped.requestId).toBe("gw_1");
  });

  it("maps 402 to a top-up action with spend-limit wording", () => {
    const mapped = mapApiError(
      new ApiError("low", { status: 402, code: "spend_limit_reached" }),
    );
    expect(mapped.action).toBe("topup");
    expect(mapped.message).toMatch(/spend limit/i);
  });

  it("maps 402 without a code to insufficient balance", () => {
    const mapped = mapApiError(new ApiError("low", { status: 402 }));
    expect(mapped.title).toBe("Insufficient balance");
  });

  it("maps 403 ip_not_allowed with a specific message", () => {
    const mapped = mapApiError(new ApiError("ip", { status: 403, code: "ip_not_allowed" }));
    expect(mapped.message).toMatch(/IP address/i);
  });

  it("maps 404", () => {
    expect(mapApiError(new ApiError("x", { status: 404 })).title).toBe("Not found");
  });

  it("maps 429 with retry-after seconds", () => {
    const mapped = mapApiError(
      new ApiError("slow down", { status: 429, retryAfterSeconds: 12 }),
    );
    expect(mapped.action).toBe("retry");
    expect(mapped.retryAfterSeconds).toBe(12);
    expect(mapped.message).toContain("12s");
  });

  it("maps 5xx to a retryable generic error", () => {
    const mapped = mapApiError(new ApiError("boom", { status: 503, requestId: "gw_2" }));
    expect(mapped.title).toBe("Server error");
    expect(mapped.action).toBe("retry");
    expect(mapped.requestId).toBe("gw_2");
    expect(mapped.message).toContain("Reference: gw_2");
    expect(mapApiError(new ApiError("boom", { status: 500 })).message).not.toContain("Reference");
  });

  it("maps network failures (status 0)", () => {
    const mapped = mapApiError(new ApiError("offline", { status: 0 }));
    expect(mapped.title).toBe("Network error");
    expect(mapped.action).toBe("retry");
  });

  it("never leaks internals for unknown errors", () => {
    const mapped = mapApiError(new Error("ECONNREFUSED at 10.0.0.1"));
    expect(mapped.message).not.toContain("10.0.0.1");
    expect(mapped.title).toBe("Something went wrong");
  });
});
