import { AlertTriangle, CheckCircle2, Loader2, RefreshCw, WifiOff } from "lucide-react";

import { Button } from "@/components/ui/button";
import type { ReadinessState } from "@/lib/readiness";
import { cn } from "@/lib/utils";

const COPY: Record<Exclude<ReadinessState, "idle">, { title: string; body: string }> = {
  connecting: { title: "Connecting to server…", body: "Checking that the API is reachable." },
  waking: {
    title: "Waking up the server…",
    body: "The server was idle and is starting up. This can take up to a minute. You can keep filling in the form.",
  },
  retrying: { title: "Retrying connection…", body: "Checking the API again." },
  ready: { title: "Server ready", body: "" },
  offline: {
    title: "You appear to be offline",
    body: "Check your internet connection, then retry.",
  },
  timeout: {
    title: "Connection timed out",
    body: "The server did not respond in time. Your form data is kept. Retry when you are ready.",
  },
};

/** Inline, accessible backend-connection banner for the auth forms. */
export function ConnectionStatus({
  state,
  onRetry,
  className,
}: {
  state: ReadinessState;
  onRetry: () => void;
  className?: string;
}) {
  if (state === "idle") return null;
  const copy = COPY[state];

  if (state === "ready") {
    return (
      <p
        className={cn("flex items-center gap-1.5 text-xs text-muted-foreground", className)}
        role="status"
        aria-live="polite"
        data-testid="connection-status"
        data-state={state}
      >
        <CheckCircle2 className="h-3.5 w-3.5 text-success" aria-hidden /> {copy.title}
      </p>
    );
  }

  const failed = state === "timeout" || state === "offline";
  const Icon = state === "offline" ? WifiOff : failed ? AlertTriangle : Loader2;

  return (
    <div
      className={cn(
        "flex items-start gap-2.5 rounded-md border p-3 text-sm",
        failed ? "border-destructive/40 bg-destructive/10" : "border-border bg-muted/50",
        className,
      )}
      role={failed ? "alert" : "status"}
      aria-live="polite"
      data-testid="connection-status"
      data-state={state}
    >
      <Icon
        className={cn(
          "mt-0.5 h-4 w-4 shrink-0",
          failed ? "text-destructive" : "animate-spin text-muted-foreground",
        )}
        aria-hidden
      />
      <div className="flex-1 space-y-1">
        <p className="font-medium">{copy.title}</p>
        {copy.body && <p className="text-xs text-muted-foreground">{copy.body}</p>}
      </div>
      {failed && (
        <Button type="button" size="sm" variant="outline" onClick={onRetry}>
          <RefreshCw className="h-3.5 w-3.5" /> Retry
        </Button>
      )}
    </div>
  );
}
