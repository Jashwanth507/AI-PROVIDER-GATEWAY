import { useQueryClient } from "@tanstack/react-query";
import { useCallback, useMemo, useState, type ReactNode } from "react";

import { ApiKeyContext } from "@/auth/api-key-context";

/**
 * Holds the gateway API key in memory only (never localStorage /
 * sessionStorage) for the current browser session. Used by every `/v1/*`
 * call, which the backend authenticates by API key rather than JWT.
 */
export function ApiKeyProvider({ children }: { children: ReactNode }) {
  const [apiKey, setApiKeyState] = useState<string | null>(null);
  const queryClient = useQueryClient();

  const setApiKey = useCallback(
    (key: string) => {
      const trimmed = key.trim();
      setApiKeyState(trimmed || null);
      // Data fetched under a different key must never be reused.
      queryClient.clear();
    },
    [queryClient],
  );

  const clearApiKey = useCallback(() => {
    setApiKeyState(null);
    queryClient.clear();
  }, [queryClient]);

  const value = useMemo(
    () => ({ apiKey, setApiKey, clearApiKey }),
    [apiKey, setApiKey, clearApiKey],
  );

  return <ApiKeyContext.Provider value={value}>{children}</ApiKeyContext.Provider>;
}
