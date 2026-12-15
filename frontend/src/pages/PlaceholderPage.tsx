import { Construction } from "lucide-react";

import { Badge } from "@/components/ui/badge";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";

export function PlaceholderPage({
  title,
  milestone,
  description,
  requiresApi = false,
}: {
  title: string;
  milestone: string;
  description?: string;
  requiresApi?: boolean;
}) {
  return (
    <div className="mx-auto max-w-2xl space-y-6">
      <div className="flex items-center justify-between gap-2">
        <h1 className="text-2xl font-semibold tracking-tight">{title}</h1>
        <Badge variant="outline">{milestone}</Badge>
      </div>
      <Card>
        <CardHeader>
          <CardTitle className="flex items-center gap-2 text-base">
            <Construction className="h-4 w-4 text-muted-foreground" aria-hidden />
            Coming soon
          </CardTitle>
          <CardDescription>
            {description ??
              (requiresApi
                ? "This screen needs a backend API that does not exist yet. It is documented in docs/frontend-api-contract.md §6."
                : `This screen is planned for milestone ${milestone}.`)}
          </CardDescription>
        </CardHeader>
        <CardContent>
          <p className="text-sm text-muted-foreground">
            No data is shown here yet on purpose: the UI never invents values or fakes a backend response.
          </p>
        </CardContent>
      </Card>
    </div>
  );
}
