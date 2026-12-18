import { useCallback, useEffect, useRef, useState } from "react";

import { type ReadinessState, waitForBackendReady } from "@/lib/readiness";

export type ReadinessResult = "ready" | "offline" | "timeout" | "aborted";

/**
 * Probe the API as soon as an auth page mounts so a sleeping backend starts
 * waking while the user is still typing. `ensureReady()` waits for the same
 * probe (or starts a new one) before a submit.
 */
export function useBackendReadiness(options: { budgetMs?: number } = {}) {
  const { budgetMs } = options;
  const [state, setState] = useState<ReadinessState>("idle");
  const controllerRef = useRef<AbortController | null>(null);
  const pendingRef = useRef<Promise<ReadinessResult> | null>(null);
  const mountedRef = useRef(true);

  const start = useCallback(
    (isRetry: boolean): Promise<ReadinessResult> => {
      controllerRef.current?.abort();
      const controller = new AbortController();
      controllerRef.current = controller;
      const run = waitForBackendReady({
        signal: controller.signal,
        budgetMs,
        isRetry,
        onState: (next) => {
          if (mountedRef.current && !controller.signal.aborted) setState(next);
        },
      })
        .catch((): ReadinessResult => "aborted")
        .finally(() => {
          if (pendingRef.current === run) pendingRef.current = null;
        });
      pendingRef.current = run;
      return run;
    },
    [budgetMs],
  );

  useEffect(() => {
    mountedRef.current = true;
    void start(false);
    return () => {
      mountedRef.current = false;
      controllerRef.current?.abort();
    };
  }, [start]);

  const ensureReady = useCallback((): Promise<ReadinessResult> => {
    if (state === "ready") return Promise.resolve("ready");
    if (pendingRef.current) return pendingRef.current;
    return start(state === "timeout" || state === "offline");
  }, [start, state]);

  const retry = useCallback(() => start(true), [start]);

  return { state, ensureReady, retry };
}
