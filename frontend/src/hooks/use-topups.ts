import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { apiRequest, type Schemas } from "@/api/client";
import { useAuth } from "@/auth/auth-context";

export type TopupOrderOut = Schemas["TopupOrderOut"];
export type TopupCreateOut = Schemas["TopupCreateOut"];

/**
 * Wallet top-ups are JWT-authenticated (`/auth` style), unlike the rest of
 * `/v1/*` which uses gateway API keys. Do not override the ambient token.
 */
export function useTopups() {
  const { status } = useAuth();
  return useQuery({
    queryKey: ["topups"],
    queryFn: () => apiRequest<TopupOrderOut[]>("/v1/wallet/topups"),
    enabled: status === "authenticated",
  });
}

export function useCreateTopup() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (payload: { amount: number; currency?: string | null }) =>
      apiRequest<TopupCreateOut>("/v1/wallet/topups", {
        method: "POST",
        body: payload,
      }),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["topups"] });
    },
  });
}
