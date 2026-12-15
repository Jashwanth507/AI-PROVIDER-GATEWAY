import { KeyRound } from "lucide-react";
import { useState, type ReactNode } from "react";
import { Link } from "react-router-dom";

import { useApiKey } from "@/auth/api-key-context";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";

/**
 * Gate for screens backed by `/v1/*` endpoints: they authenticate with a
 * gateway API key, not the dashboard JWT. The key is kept in memory only.
 */
export function ApiKeyGate({ children }: { children: ReactNode }) {
  const { apiKey, setApiKey } = useApiKey();
  const [value, setValue] = useState("");

  if (apiKey) return <>{children}</>;

  return (
    <Card className="mx-auto max-w-lg">
      <CardHeader>
        <CardTitle className="flex items-center gap-2 text-base">
          <KeyRound className="h-4 w-4" aria-hidden /> Connect an API key
        </CardTitle>
        <CardDescription>
          These endpoints authenticate with a gateway API key. Create one under{" "}
          <Link to="/keys" className="font-medium underline underline-offset-4">
            API Keys
          </Link>{" "}
          and paste it here.
        </CardDescription>
      </CardHeader>
      <CardContent>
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
          <Button type="submit" disabled={!value.trim()}>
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
