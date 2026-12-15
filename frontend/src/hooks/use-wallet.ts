import { useQuery } from "@tanstack/react-query";

import { apiRequest, type WalletOut } from "@/api/client";
import { useApiKey } from "@/auth/api-key-context";
import { useAuth } from "@/auth/auth-context";

export function useWallet() {
  const { status } = useAuth();
  const { apiKey } = useApiKey();
  return useQuery({
    queryKey: ["wallet", Boolean(apiKey)],
    queryFn: () => apiRequest<WalletOut>("/v1/wallet", { token: apiKey }),
    enabled: status === "authenticated" && Boolean(apiKey),
    staleTime: 30_000,
  });
}
