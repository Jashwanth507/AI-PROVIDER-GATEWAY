import { KeyRound, RefreshCw } from "lucide-react";
import { useEffect, useRef, useState, type ReactNode } from "react";

import { mapApiError } from "@/api/errors";
import { useApiKey } from "@/auth/api-key-context";
import { useCreateApiKey } from "@/hooks/use-api-keys";
import { temporaryKeyPayload } from "@/lib/temporary-key";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";

/**
 * Gate for `/v1/*` generation screens.
 *
 * A logged-in user never pastes a key: on first use a short-lived, tenant-scoped
 * "playground-…" key (24h, revocable under API Keys) is created with their JWT
 * and kept for this tab only (sessionStorage, cleared on sign-out). Its plaintext
 * is shown nowhere.
 */
// One provisioning request per page load for the whole app: a remount of the
// gate (route change, auth refresh, cache reset) reuses the same key instead
// of minting another one. Only a failed request is retried.
let provisioned: Promise<{ api_key: string }> | null = null;

export function ApiKeyGate({ children }: { children: ReactNode }) {
  const { apiKey, setApiKey } = useApiKey();
  const createKey = useCreateApiKey();
  const [error, setError] = useState<string | null>(null);
  const provisioning = useRef(false);

  useEffect(() => {
    if (apiKey || provisioning.current) return;
    provisioning.current = true;
    setError(null);
    provisioned ??= createKey.mutateAsync(temporaryKeyPayload()).catch((caught: unknown) => {
      provisioned = null;
      throw caught;
    });
    provisioned
      .then((created) => setApiKey(created.api_key))
      .catch((caught) => {
        const mapped = mapApiError(caught);
        setError(mapped.requestId ? `${mapped.message} (request ${mapped.requestId})` : mapped.message);
      })
      .finally(() => {
        provisioning.current = false;
      });
  }, [apiKey, createKey, setApiKey]);

  if (apiKey) return <>{children}</>;

  return (
    <Card className="mx-auto max-w-lg">
      <CardHeader>
        <CardTitle className="flex items-center gap-2 text-base">
          <KeyRound className="h-4 w-4" aria-hidden /> Preparing your playground session
        </CardTitle>
        <CardDescription>
          A short-lived API key is created automatically for your account. No key pasting needed.
        </CardDescription>
      </CardHeader>
      <CardContent className="space-y-3">
        {error ? (
          <>
            <p className="rounded-md border border-destructive/40 bg-destructive/10 p-2.5 text-sm text-destructive" role="alert">
              {error}
            </p>
            <Button
              variant="outline"
              onClick={() => {
                setError(null);
                provisioning.current = false;
                createKey
                  .mutateAsync(temporaryKeyPayload())
                  .then((created) => setApiKey(created.api_key))
                  .catch((caught) => setError(mapApiError(caught).message));
              }}
            >
              <RefreshCw className="h-3.5 w-3.5" /> Retry
            </Button>
          </>
        ) : (
          <div className="space-y-2" role="status" aria-label="Creating session key">
            <Skeleton className="h-4 w-3/4" />
            <Skeleton className="h-4 w-1/2" />
          </div>
        )}
      </CardContent>
    </Card>
  );
}
