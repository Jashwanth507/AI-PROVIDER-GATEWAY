import { useQuery } from "@tanstack/react-query";

import { apiRequest, type Schemas } from "@/api/client";
import { useApiKey } from "@/auth/api-key-context";
import { useAuth } from "@/auth/auth-context";

export type WalletTransactionList = Schemas["WalletTransactionList"];

export function useTransactions(limit = 100, offset = 0) {
  const { status } = useAuth();
  const { apiKey } = useApiKey();
  return useQuery({
    queryKey: ["wallet-transactions", limit, offset, Boolean(apiKey)],
    queryFn: () =>
      apiRequest<WalletTransactionList>(
        `/v1/wallet/transactions?limit=${limit}&offset=${offset}`,
        { token: apiKey },
      ),
    enabled: status === "authenticated" && Boolean(apiKey),
    staleTime: 15_000,
  });
}

export function useReservations(limit = 50, offset = 0) {
  const { status } = useAuth();
  const { apiKey } = useApiKey();
  return useQuery({
    queryKey: ["wallet-reservations", limit, offset, Boolean(apiKey)],
    queryFn: () =>
      apiRequest<WalletTransactionList>(
        `/v1/wallet/reservations?limit=${limit}&offset=${offset}`,
        { token: apiKey },
      ),
    enabled: status === "authenticated" && Boolean(apiKey),
    staleTime: 15_000,
  });
}
