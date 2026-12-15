import type { LucideIcon } from "lucide-react";
import type { ReactNode } from "react";

import { Card, CardDescription, CardHeader } from "@/components/ui/card";

export function KpiCard({
  title,
  icon: Icon,
  children,
  hint,
}: {
  title: string;
  icon?: LucideIcon;
  children: ReactNode;
  hint?: ReactNode;
}) {
  return (
    <Card>
      <CardHeader className="pb-2">
        <CardDescription className="flex items-center gap-2">
          {Icon && <Icon className="h-4 w-4" aria-hidden />} {title}
        </CardDescription>
        {children}
        {hint && <p className="text-xs text-muted-foreground">{hint}</p>}
      </CardHeader>
    </Card>
  );
}
