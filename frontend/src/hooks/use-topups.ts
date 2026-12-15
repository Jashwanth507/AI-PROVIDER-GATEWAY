import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { apiRequest, type Schemas } from "@/api/client";
import { useApiKey } from "@/auth/api-key-context";
import { useAuth } from "@/auth/auth-context";

export type TopupOrderOut = Schemas["TopupOrderOut"];
export type TopupCreateOut = Schemas["TopupCreateOut"];

export function useTopups() {
  const { status } = useAuth();
  const { apiKey } = useApiKey();
  return useQuery({
    queryKey: ["topups", Boolean(apiKey)],
    queryFn: () => apiRequest<TopupOrderOut[]>("/v1/wallet/topups", { token: apiKey }),
    enabled: status === "authenticated" && Boolean(apiKey),
  });
}

export function useCreateTopup() {
  const queryClient = useQueryClient();
  const { apiKey } = useApiKey();
  return useMutation({
    mutationFn: (payload: { amount: number; currency?: string | null }) =>
      apiRequest<TopupCreateOut>("/v1/wallet/topups", {
        method: "POST",
        body: payload,
        token: apiKey,
      }),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["topups"] });
    },
  });
}
