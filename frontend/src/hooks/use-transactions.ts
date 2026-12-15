import { useQuery } from "@tanstack/react-query";

import { apiRequest } from "@/api/client";
import type { Schemas } from "@/api/client";
import { useAuth } from "@/auth/auth-context";

export type WalletTransactionList = Schemas["WalletTransactionList"];

export function useTransactions(limit = 100) {
  const { status } = useAuth();
  return useQuery({
    queryKey: ["wallet-transactions", limit],
    queryFn: () =>
      apiRequest<WalletTransactionList>(`/v1/wallet/transactions?limit=${limit}&offset=0`),
    enabled: status === "authenticated",
    staleTime: 15_000,
  });
}
