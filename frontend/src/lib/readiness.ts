/**
 * Backend readiness polling.
 *
 * The production API runs on a Render free instance that sleeps after ~15
 * minutes idle. While it wakes (~50s observed), Render answers with its own
 * "Application loading" page, which carries no CORS headers, so a browser
 * `fetch` fails exactly like a network outage. Polling the cheap, dependency
 * free `/health/live` endpoint before a form submit lets the UI explain the
 * wait instead of failing a registration/login request.
 *
 * - bounded exponential backoff with jitter
 * - a total waiting budget, then "timeout"
 * - abortable via AbortSignal
 * - a short "ready" cache so consecutive submits do not re-probe
 */

import { API_BASE_URL } from "@/api/client";

export type ReadinessState =
  | "idle"
  | "connecting"
  | "waking"
  | "retrying"
  | "ready"
  | "offline"
  | "timeout";

export interface WaitForBackendOptions {
  baseUrl?: string;
  signal?: AbortSignal;
  /** Total time to keep polling before giving up. */
  budgetMs?: number;
  initialDelayMs?: number;
  maxDelayMs?: number;
  /** Per-probe timeout. */
  probeTimeoutMs?: number;
  /** After this long without success the state becomes "waking". */
  wakingAfterMs?: number;
  /** Mark the first reported state as "retrying" instead of "connecting". */
  isRetry?: boolean;
  onState?: (state: ReadinessState) => void;
  fetchImpl?: typeof fetch;
  sleep?: (ms: number, signal?: AbortSignal) => Promise<void>;
  random?: () => number;
  now?: () => number;
  isOnline?: () => boolean;
}

export const READY_CACHE_MS = 60_000;
let lastReadyAt: number | null = null;

export function markBackendReady(at: number = Date.now()): void {
  lastReadyAt = at;
}

export function resetReadinessCache(): void {
  lastReadyAt = null;
}

export function isBackendKnownReady(now: number = Date.now()): boolean {
  return lastReadyAt !== null && now - lastReadyAt < READY_CACHE_MS;
}

function abortError(): DOMException {
  return new DOMException("Aborted", "AbortError");
}

export function defaultSleep(ms: number, signal?: AbortSignal): Promise<void> {
  return new Promise((resolve, reject) => {
    if (signal?.aborted) {
      reject(abortError());
      return;
    }
    const timer = setTimeout(() => {
      signal?.removeEventListener("abort", onAbort);
      resolve();
    }, ms);
    const onAbort = () => {
      clearTimeout(timer);
      reject(abortError());
    };
    signal?.addEventListener("abort", onAbort, { once: true });
  });
}

/** Exponential backoff with "equal jitter": half fixed, half random. */
export function backoffDelay(
  attempt: number,
  initialDelayMs: number,
  maxDelayMs: number,
  random: () => number = Math.random,
): number {
  const exp = Math.min(maxDelayMs, initialDelayMs * 2 ** attempt);
  return Math.round(exp / 2 + random() * (exp / 2));
}

async function probe(
  url: string,
  fetchImpl: typeof fetch,
  timeoutMs: number,
  outer?: AbortSignal,
): Promise<boolean> {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), timeoutMs);
  const onOuterAbort = () => controller.abort();
  outer?.addEventListener("abort", onOuterAbort, { once: true });
  try {
    const response = await fetchImpl(url, {
      method: "GET",
      cache: "no-store",
      signal: controller.signal,
    });
    return response.ok;
  } catch {
    if (outer?.aborted) throw abortError();
    return false;
  } finally {
    clearTimeout(timer);
    outer?.removeEventListener("abort", onOuterAbort);
  }
}

/**
 * Resolve to "ready", "offline" or "timeout". Rejects with AbortError when
 * the signal aborts. Never throws for network failures.
 */
export async function waitForBackendReady(
  options: WaitForBackendOptions = {},
): Promise<"ready" | "offline" | "timeout"> {
  const {
    baseUrl = API_BASE_URL,
    signal,
    budgetMs = 90_000,
    initialDelayMs = 1_000,
    maxDelayMs = 8_000,
    probeTimeoutMs = 8_000,
    wakingAfterMs = 3_000,
    isRetry = false,
    onState,
    fetchImpl = (...args) => fetch(...args),
    sleep = defaultSleep,
    random = Math.random,
    now = Date.now,
    isOnline = () => (typeof navigator === "undefined" ? true : navigator.onLine !== false),
  } = options;

  if (signal?.aborted) throw abortError();

  if (isBackendKnownReady(now())) {
    onState?.("ready");
    return "ready";
  }

  if (!isOnline()) {
    onState?.("offline");
    return "offline";
  }

  const url = `${baseUrl.replace(/\/$/, "")}/health/live`;
  const started = now();
  let reported: ReadinessState = isRetry ? "retrying" : "connecting";
  onState?.(reported);

  for (let attempt = 0; ; attempt += 1) {
    if (await probe(url, fetchImpl, probeTimeoutMs, signal)) {
      markBackendReady(now());
      onState?.("ready");
      return "ready";
    }
    if (!isOnline()) {
      onState?.("offline");
      return "offline";
    }

    const elapsed = now() - started;
    if (elapsed >= budgetMs) {
      onState?.("timeout");
      return "timeout";
    }
    if (reported !== "waking" && elapsed >= wakingAfterMs) {
      reported = "waking";
      onState?.(reported);
    }

    const delay = Math.min(
      backoffDelay(attempt, initialDelayMs, maxDelayMs, random),
      Math.max(0, budgetMs - elapsed),
    );
    await sleep(delay, signal);
  }
}
