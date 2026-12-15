import { useQuery } from "@tanstack/react-query";

import { apiRequest } from "@/api/client";
import type { ModelListResponse } from "@/hooks/use-models";

export interface PublicPrice {
  model_id: string;
  model_name: string;
  display_name: string;
  provider_name: string;
  provider_is_mock: boolean;
  currency: string;
  input_price_per_million: string;
  output_price_per_million: string;
}

/** Public catalogue endpoints (no auth) used by the landing page. */
export function usePublicModels() {
  return useQuery({
    queryKey: ["public-models"],
    queryFn: () => apiRequest<ModelListResponse>("/v1/public/models"),
    staleTime: 60_000,
  });
}

export function usePublicPricing() {
  return useQuery({
    queryKey: ["public-pricing"],
    queryFn: () => apiRequest<PublicPrice[]>("/v1/public/pricing"),
    staleTime: 60_000,
  });
}
