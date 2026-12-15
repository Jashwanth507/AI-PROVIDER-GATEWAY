import { useQuery } from "@tanstack/react-query";

import { apiRequest, type Schemas } from "@/api/client";
import { useAuth } from "@/auth/auth-context";

export type ModelOut = Schemas["ModelOut"];
export type ModelListResponse = Schemas["ModelListResponse"];

export interface ModelFilters {
  capability?: string;
  streaming?: boolean;
}

export function useModels(filters: ModelFilters = {}) {
  const { status } = useAuth();
  const params = new URLSearchParams();
  if (filters.capability) params.set("capability", filters.capability);
  if (filters.streaming) params.set("streaming", "true");
  const query = params.toString();
  return useQuery({
    queryKey: ["models", filters.capability ?? "", Boolean(filters.streaming)],
    queryFn: () =>
      apiRequest<ModelListResponse>(`/v1/models${query ? `?${query}` : ""}`),
    enabled: status === "authenticated",
    staleTime: 60_000,
  });
}
