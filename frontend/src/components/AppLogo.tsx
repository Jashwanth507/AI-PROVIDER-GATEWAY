import { Waypoints } from "lucide-react";

import { cn } from "@/lib/utils";

export function AppLogo({ className, compact = false }: { className?: string; compact?: boolean }) {
  return (
    <div className={cn("flex items-center gap-2", className)}>
      <div className="flex h-8 w-8 shrink-0 items-center justify-center rounded-lg bg-primary text-primary-foreground">
        <Waypoints className="h-4 w-4" aria-hidden />
      </div>
      {!compact && (
        <div className="leading-tight">
          <div className="text-sm font-semibold">AI Gateway</div>
          <div className="text-[10px] uppercase tracking-wide text-muted-foreground">Provider platform</div>
        </div>
      )}
    </div>
  );
}
