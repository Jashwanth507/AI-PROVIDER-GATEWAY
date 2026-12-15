import { KeyRound, Zap } from "lucide-react";
import { useState, type ReactNode } from "react";
import { Link } from "react-router-dom";
import { toast } from "sonner";

import { mapApiError } from "@/api/errors";
import { useApiKey } from "@/auth/api-key-context";
import { useCreateApiKey } from "@/hooks/use-api-keys";
import { temporaryKeyPayload } from "@/lib/temporary-key";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";

/**
 * Gate for screens backed by `/v1/*` generation endpoints, which authenticate
 * with a gateway API key (wallet/billing reads use the JWT and are not gated).
 * The key is kept in memory only.
 */
export function ApiKeyGate({ children }: { children: ReactNode }) {
  const { apiKey, setApiKey } = useApiKey();
  const createKey = useCreateApiKey();
  const [value, setValue] = useState("");

  if (apiKey) return <>{children}</>;

  const createTemporaryKey = async () => {
    try {
      const created = await createKey.mutateAsync(temporaryKeyPayload());
      setApiKey(created.api_key);
      toast.success("Temporary API key created for this session");
    } catch (error) {
      const mapped = mapApiError(error);
      toast.error(mapped.title, { description: mapped.message });
    }
  };

  return (
    <Card className="mx-auto max-w-lg">
      <CardHeader>
        <CardTitle className="flex items-center gap-2 text-base">
          <KeyRound className="h-4 w-4" aria-hidden /> Connect an API key
        </CardTitle>
        <CardDescription>
          Generation endpoints authenticate with a gateway API key. Create one instantly below, or
          paste an existing key.
        </CardDescription>
      </CardHeader>
      <CardContent className="space-y-5">
        <div className="space-y-2">
          <Button onClick={createTemporaryKey} disabled={createKey.isPending} className="w-full sm:w-auto">
            <Zap className="h-4 w-4" />
            {createKey.isPending ? "Creating…" : "Create a temporary key"}
          </Button>
          <p className="text-xs text-muted-foreground">
            Creates a 24-hour key named <code>playground-…</code> with both scopes and connects it to
            this session. Existing keys cannot be shown again (only their hash is stored), so this is
            the fastest way to test. Manage or revoke keys under{" "}
            <Link to="/keys" className="font-medium underline underline-offset-4">
              API Keys
            </Link>
            .
          </p>
        </div>

        <div className="flex items-center gap-2 text-xs text-muted-foreground">
          <div className="h-px flex-1 bg-border" />
          or paste an existing key
          <div className="h-px flex-1 bg-border" />
        </div>

        <form
          className="space-y-3"
          onSubmit={(event) => {
            event.preventDefault();
            if (value.trim()) setApiKey(value);
          }}
        >
          <div className="space-y-2">
            <Label htmlFor="gate-key">API key</Label>
            <Input
              id="gate-key"
              type="password"
              autoComplete="off"
              placeholder="aig_live_…"
              value={value}
              onChange={(event) => setValue(event.target.value)}
            />
          </div>
          <Button type="submit" variant="secondary" disabled={!value.trim()}>
            Use key for this session
          </Button>
          <p className="text-xs text-muted-foreground">
            Kept in memory only (cleared on reload) and never stored in the browser.
          </p>
        </form>
      </CardContent>
    </Card>
  );
}
