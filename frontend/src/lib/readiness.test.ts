import {
  backoffDelay,
  isBackendKnownReady,
  markBackendReady,
  resetReadinessCache,
  waitForBackendReady,
  type ReadinessState,
} from "@/lib/readiness";

function okResponse(): Response {
  return { ok: true, status: 200 } as Response;
}

/** Fake clock: sleep advances time instantly. */
function fakeClock() {
  let t = 0;
  const sleeps: number[] = [];
  return {
    now: () => t,
    sleep: async (ms: number, signal?: AbortSignal) => {
      if (signal?.aborted) throw new DOMException("Aborted", "AbortError");
      sleeps.push(ms);
      t += ms;
    },
    sleeps,
  };
}

beforeEach(() => resetReadinessCache());

describe("backoffDelay", () => {
  it("grows exponentially, is capped, and keeps jitter within [exp/2, exp]", () => {
    expect(backoffDelay(0, 1000, 8000, () => 0)).toBe(500);
    expect(backoffDelay(0, 1000, 8000, () => 1)).toBe(1000);
    expect(backoffDelay(2, 1000, 8000, () => 1)).toBe(4000);
    expect(backoffDelay(10, 1000, 8000, () => 1)).toBe(8000);
    expect(backoffDelay(10, 1000, 8000, () => 0)).toBe(4000);
  });
});

describe("waitForBackendReady", () => {
  it("returns ready on the first successful probe of /health/live", async () => {
    const fetchImpl = vi.fn().mockResolvedValue(okResponse());
    const states: ReadinessState[] = [];
    const result = await waitForBackendReady({
      baseUrl: "https://api.example/",
      fetchImpl,
      onState: (s) => states.push(s),
      isOnline: () => true,
    });
    expect(result).toBe("ready");
    expect(states).toEqual(["connecting", "ready"]);
    expect(fetchImpl.mock.calls[0][0]).toBe("https://api.example/health/live");
    expect(isBackendKnownReady()).toBe(true);
  });

  it("reports waking during a cold start, then ready", async () => {
    const clock = fakeClock();
    // Render's interstitial has no CORS headers -> fetch rejects.
    const fetchImpl = vi
      .fn()
      .mockRejectedValueOnce(new TypeError("Failed to fetch"))
      .mockRejectedValueOnce(new TypeError("Failed to fetch"))
      .mockRejectedValueOnce(new TypeError("Failed to fetch"))
      .mockResolvedValue(okResponse());
    const states: ReadinessState[] = [];
    const result = await waitForBackendReady({
      fetchImpl,
      onState: (s) => states.push(s),
      now: clock.now,
      sleep: clock.sleep,
      random: () => 1,
      isOnline: () => true,
    });
    expect(result).toBe("ready");
    expect(states).toEqual(["connecting", "waking", "ready"]);
    expect(clock.sleeps).toEqual([1000, 2000, 4000]);
  });

  it("treats a non-OK response as not ready", async () => {
    const clock = fakeClock();
    const fetchImpl = vi
      .fn()
      .mockResolvedValueOnce({ ok: false, status: 503 } as Response)
      .mockResolvedValue(okResponse());
    const result = await waitForBackendReady({
      fetchImpl,
      now: clock.now,
      sleep: clock.sleep,
      isOnline: () => true,
    });
    expect(result).toBe("ready");
    expect(fetchImpl).toHaveBeenCalledTimes(2);
  });

  it("stops at the budget with timeout and never exceeds it", async () => {
    const clock = fakeClock();
    const fetchImpl = vi.fn().mockRejectedValue(new TypeError("Failed to fetch"));
    const states: ReadinessState[] = [];
    const result = await waitForBackendReady({
      fetchImpl,
      budgetMs: 20_000,
      onState: (s) => states.push(s),
      now: clock.now,
      sleep: clock.sleep,
      random: () => 1,
      isOnline: () => true,
    });
    expect(result).toBe("timeout");
    expect(states.at(-1)).toBe("timeout");
    expect(clock.now()).toBeLessThanOrEqual(20_000);
    expect(isBackendKnownReady()).toBe(false);
  });

  it("returns offline without probing when the browser is offline", async () => {
    const fetchImpl = vi.fn();
    const result = await waitForBackendReady({ fetchImpl, isOnline: () => false });
    expect(result).toBe("offline");
    expect(fetchImpl).not.toHaveBeenCalled();
  });

  it("rejects with AbortError when aborted while waiting", async () => {
    const controller = new AbortController();
    const fetchImpl = vi.fn().mockImplementation(async () => {
      controller.abort();
      throw new TypeError("Failed to fetch");
    });
    await expect(
      waitForBackendReady({ fetchImpl, signal: controller.signal, isOnline: () => true }),
    ).rejects.toMatchObject({ name: "AbortError" });
  });

  it("skips probing while a recent ready result is cached", async () => {
    markBackendReady();
    const fetchImpl = vi.fn();
    expect(await waitForBackendReady({ fetchImpl })).toBe("ready");
    expect(fetchImpl).not.toHaveBeenCalled();
  });

  it("starts in the retrying state for a manual retry", async () => {
    const states: ReadinessState[] = [];
    await waitForBackendReady({
      fetchImpl: vi.fn().mockResolvedValue(okResponse()),
      isRetry: true,
      onState: (s) => states.push(s),
      isOnline: () => true,
    });
    expect(states[0]).toBe("retrying");
  });
});
