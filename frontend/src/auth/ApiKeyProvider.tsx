import { useQueryClient } from "@tanstack/react-query";
import { useCallback, useEffect, useMemo, useRef, useState, type ReactNode } from "react";

import { ApiKeyContext } from "@/auth/api-key-context";
import { useAuth } from "@/auth/auth-context";

/** sessionStorage slot for the playground session key (per tab, like the JWT). */
export const SESSION_KEY_STORAGE = "apg.playground_key";

interface StoredKey {
  userId: string;
  key: string;
}

function readStored(userId: string | null): string | null {
  if (!userId) return null;
  try {
    const raw = sessionStorage.getItem(SESSION_KEY_STORAGE);
    if (!raw) return null;
    const parsed = JSON.parse(raw) as StoredKey;
    return parsed.userId === userId && parsed.key ? parsed.key : null;
  } catch {
    return null;
  }
}

/**
 * Holds the gateway API key used by every `/v1/*` call, which the backend
 * authenticates by API key rather than JWT.
 *
 * Like the login token, the key survives a page reload through
 * sessionStorage (this tab only), bound to the signed-in user. Without
 * that, every reload of a generation page minted a fresh playground key.
 * It is dropped on logout or when a different user signs in.
 */
export function ApiKeyProvider({ children }: { children: ReactNode }) {
  const { user, status } = useAuth();
  const userId = user?.id ?? null;
  const [state, setState] = useState<{ userId: string | null; key: string | null }>(() => ({
    userId,
    key: readStored(userId),
  }));
  const queryClient = useQueryClient();
  // Latest signed-in user for callbacks created during an earlier render.
  const userIdRef = useRef(userId);
  useEffect(() => {
    userIdRef.current = userId;
  }, [userId]);

  // Follow the signed-in user: restore their stored key, or forget a
  // previous user's key.
  if (state.userId !== userId && status !== "loading") {
    setState({ userId, key: readStored(userId) });
  }

  useEffect(() => {
    if (status === "anonymous") sessionStorage.removeItem(SESSION_KEY_STORAGE);
  }, [status]);

  const setApiKey = useCallback(
    (key: string) => {
      const trimmed = key.trim() || null;
      const owner = userIdRef.current;
      setState({ userId: owner, key: trimmed });
      if (trimmed && owner) {
        sessionStorage.setItem(SESSION_KEY_STORAGE, JSON.stringify({ userId: owner, key: trimmed }));
      } else {
        sessionStorage.removeItem(SESSION_KEY_STORAGE);
      }
      // Data fetched under a different key must never be reused.
      queryClient.clear();
    },
    [queryClient],
  );

  const clearApiKey = useCallback(() => {
    setState({ userId: userIdRef.current, key: null });
    sessionStorage.removeItem(SESSION_KEY_STORAGE);
    queryClient.clear();
  }, [queryClient]);

  const apiKey = state.userId === userId ? state.key : null;
  const value = useMemo(
    () => ({ apiKey, setApiKey, clearApiKey }),
    [apiKey, setApiKey, clearApiKey],
  );

  return <ApiKeyContext.Provider value={value}>{children}</ApiKeyContext.Provider>;
}
