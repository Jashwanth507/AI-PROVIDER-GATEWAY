/** Hooks for the super-admin surface (`/admin/*`, JWT + SUPER_ADMIN). */

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { apiRequest, type Schemas, type WalletOut } from "@/api/client";
import { useAuth } from "@/auth/auth-context";

export interface DateRange {
  start?: string;
  end?: string;
}

function qs(params: Record<string, string | number | boolean | undefined>): string {
  const search = new URLSearchParams();
  for (const [key, value] of Object.entries(params)) {
    if (value !== undefined && value !== "") search.set(key, String(value));
  }
  const text = search.toString();
  return text ? `?${text}` : "";
}

function useAdminEnabled(): boolean {
  const { status, isAdmin } = useAuth();
  return status === "authenticated" && isAdmin;
}

// --- analytics -------------------------------------------------------------

export type AnalyticsOverview = Schemas["AnalyticsOverviewOut"];
export type UsageRow = Schemas["UsageBreakdownRowOut"];
export type CurrencyAmount = Schemas["CurrencyAmountOut"];

export function useAnalyticsOverview(range: DateRange = {}) {
  const enabled = useAdminEnabled();
  return useQuery({
    queryKey: ["admin", "analytics", "overview", range],
    queryFn: () => apiRequest<AnalyticsOverview>(`/admin/analytics/overview${qs({ start: range.start, end: range.end })}`),
    enabled,
  });
}

export function useAnalyticsUsage(range: DateRange = {}, limit = 20, offset = 0) {
  const enabled = useAdminEnabled();
  return useQuery({
    queryKey: ["admin", "analytics", "usage", range, limit, offset],
    queryFn: () => apiRequest<UsageRow[]>(`/admin/analytics/usage${qs({ ...range, limit, offset })}`),
    enabled,
  });
}

export function useAnalyticsModels(range: DateRange = {}, limit = 10) {
  const enabled = useAdminEnabled();
  return useQuery({
    queryKey: ["admin", "analytics", "models", range, limit],
    queryFn: () => apiRequest<Record<string, unknown>[]>(`/admin/analytics/models${qs({ ...range, limit })}`),
    enabled,
  });
}

export function useAnalyticsProviders(range: DateRange = {}, limit = 10) {
  const enabled = useAdminEnabled();
  return useQuery({
    queryKey: ["admin", "analytics", "providers", range, limit],
    queryFn: () => apiRequest<Record<string, unknown>[]>(`/admin/analytics/providers${qs({ ...range, limit })}`),
    enabled,
  });
}

export function useAnalyticsLatency(range: DateRange = {}) {
  const enabled = useAdminEnabled();
  return useQuery({
    queryKey: ["admin", "analytics", "latency", range],
    queryFn: () => apiRequest<Record<string, unknown>>(`/admin/analytics/latency${qs({ start: range.start, end: range.end })}`),
    enabled,
  });
}

export function useAnalyticsErrors(range: DateRange = {}) {
  const enabled = useAdminEnabled();
  return useQuery({
    queryKey: ["admin", "analytics", "errors", range],
    queryFn: () => apiRequest<Record<string, unknown>>(`/admin/analytics/errors${qs({ start: range.start, end: range.end })}`),
    enabled,
  });
}

// --- wallets ---------------------------------------------------------------

export function useAdminWallets(limit = 20, offset = 0) {
  const enabled = useAdminEnabled();
  return useQuery({
    queryKey: ["admin", "wallets", limit, offset],
    queryFn: () => apiRequest<WalletOut[]>(`/admin/wallets${qs({ limit, offset })}`),
    enabled,
  });
}

export function useAdminWallet(tenantId: string | null) {
  const enabled = useAdminEnabled();
  return useQuery({
    queryKey: ["admin", "wallet", tenantId],
    queryFn: () => apiRequest<WalletOut>(`/admin/wallets/${tenantId}`),
    enabled: enabled && Boolean(tenantId),
  });
}

export function useAdminWalletTransactions(tenantId: string | null, limit = 20, offset = 0) {
  const enabled = useAdminEnabled();
  return useQuery({
    queryKey: ["admin", "wallet-transactions", tenantId, limit, offset],
    queryFn: () =>
      apiRequest<Schemas["WalletTransactionList"]>(
        `/admin/wallets/${tenantId}/transactions${qs({ limit, offset })}`,
      ),
    enabled: enabled && Boolean(tenantId),
  });
}

export function useCreditWallet(tenantId: string | null) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (payload: { amount: string; reason: string; operation_id: string }) =>
      apiRequest<unknown>(`/admin/wallets/${tenantId}/credits`, { method: "POST", body: payload }),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["admin", "wallet"] });
      queryClient.invalidateQueries({ queryKey: ["admin", "wallets"] });
    },
  });
}

export function useAdjustWallet(tenantId: string | null) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (payload: { amount: string; reason: string; operation_id: string }) =>
      apiRequest<unknown>(`/admin/wallets/${tenantId}/adjustments`, { method: "POST", body: payload }),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["admin", "wallet"] });
      queryClient.invalidateQueries({ queryKey: ["admin", "wallets"] });
    },
  });
}

// --- models & pricing ------------------------------------------------------

export type AdminModel = Schemas["ModelOut"];
export type AdminModelCreate = Schemas["AdminModelCreate"];
export type AdminModelUpdate = Schemas["AdminModelUpdate"];

export function useAdminModels() {
  const enabled = useAdminEnabled();
  return useQuery({
    queryKey: ["admin", "models"],
    queryFn: () => apiRequest<AdminModel[]>("/admin/models"),
    enabled,
  });
}

export function useCreateAdminModel() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (payload: AdminModelCreate) =>
      apiRequest<AdminModel>("/admin/models", { method: "POST", body: payload }),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ["admin", "models"] }),
  });
}

export function useUpdateAdminModel() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: ({ modelId, payload }: { modelId: string; payload: AdminModelUpdate }) =>
      apiRequest<AdminModel>(`/admin/models/${modelId}`, { method: "PATCH", body: payload }),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ["admin", "models"] }),
  });
}

export interface PriceOut {
  id: string;
  model_id: string;
  currency: string;
  input_price_per_million: string;
  output_price_per_million: string;
  version: number;
  effective_from: string;
  effective_to?: string | null;
  is_active: boolean;
}

export interface PricingReadiness {
  models_total?: number;
  models_ready?: number;
  ready?: boolean;
  models?: Array<{
    model_id?: string;
    model_name: string;
    ready: boolean;
    issues?: string[];
    [key: string]: unknown;
  }>;
  [key: string]: unknown;
}

export function usePricingReadiness() {
  const enabled = useAdminEnabled();
  return useQuery({
    queryKey: ["admin", "pricing-readiness"],
    queryFn: () => apiRequest<PricingReadiness>("/admin/pricing/readiness"),
    enabled,
  });
}

export function useModelPrice(modelId: string | null) {
  const enabled = useAdminEnabled();
  return useQuery({
    queryKey: ["admin", "price", modelId],
    queryFn: () => apiRequest<PriceOut | null>(`/admin/pricing/${modelId}`),
    enabled: enabled && Boolean(modelId),
    retry: false,
  });
}

export function useConfigurePrice() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (payload: {
      model_id: string;
      input_price_per_million: string;
      output_price_per_million: string;
      currency?: string;
      provider_input_cost_per_million?: string | null;
      provider_output_cost_per_million?: string | null;
    }) => apiRequest<PriceOut>("/admin/pricing", { method: "POST", body: payload }),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["admin", "price"] });
      queryClient.invalidateQueries({ queryKey: ["admin", "pricing-readiness"] });
    },
  });
}

// --- providers -------------------------------------------------------------

export type ProviderOut = Schemas["ProviderOut"];

export function useAdminProviders() {
  const enabled = useAdminEnabled();
  return useQuery({
    queryKey: ["admin", "providers"],
    queryFn: () => apiRequest<ProviderOut[]>("/admin/providers"),
    enabled,
  });
}

export function useUpdateProvider() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: ({ providerId, status }: { providerId: string; status: "active" | "disabled" }) =>
      apiRequest<ProviderOut>(`/admin/providers/${providerId}`, {
        method: "PATCH",
        body: { status },
      }),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ["admin", "providers"] }),
  });
}

export function useSyncProviders() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: () => apiRequest<Record<string, unknown>>("/admin/providers/sync", { method: "POST" }),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ["admin", "providers"] }),
  });
}

// --- payments --------------------------------------------------------------

export type AdminPayment = Schemas["PaymentAdminOut"];

export function useAdminPayments(status = "", limit = 20, offset = 0) {
  const enabled = useAdminEnabled();
  return useQuery({
    queryKey: ["admin", "payments", status, limit, offset],
    queryFn: () => apiRequest<AdminPayment[]>(`/admin/payments${qs({ status, limit, offset })}`),
    enabled,
  });
}

// --- reconciliation --------------------------------------------------------

export interface ReconciliationItem {
  request_id: string;
  tenant_id: string;
  billing_status?: string | null;
  requested_model?: string | null;
  served_model?: string | null;
  reservation_id?: string | null;
  developer_charge?: string | null;
  created_at: string;
}

export interface ReconciliationDetail {
  request_id: string;
  tenant_id: string;
  requested_model?: string | null;
  served_model?: string | null;
  billing_status?: string | null;
  reservation_amount?: string | null;
  currency?: string | null;
  calculated_charge?: string | null;
  settlement_allowed: boolean;
  release_allowed: boolean;
  settlement_blocker?: string | null;
  release_blocker?: string | null;
  reconciliation_reason?: string | null;
  usage?: { id?: string; input_tokens?: number; output_tokens?: number; total_tokens?: number } | null;
  audit_entries?: Array<Record<string, unknown>>;
  [key: string]: unknown;
}

export function useReconciliationList(limit = 20, offset = 0) {
  const enabled = useAdminEnabled();
  return useQuery({
    queryKey: ["admin", "reconciliation", limit, offset],
    queryFn: () => apiRequest<ReconciliationItem[]>(`/admin/billing/reconciliation${qs({ limit, offset })}`),
    enabled,
  });
}

export function useReconciliationDetail(requestId: string | null) {
  const enabled = useAdminEnabled();
  return useQuery({
    queryKey: ["admin", "reconciliation-detail", requestId],
    queryFn: () => apiRequest<ReconciliationDetail>(`/admin/billing/reconciliation/${requestId}`),
    enabled: enabled && Boolean(requestId),
  });
}

function useReconciliationAction(action: "settle" | "release" | "keep-pending", requestId: string | null) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (payload: Record<string, unknown>) =>
      apiRequest<unknown>(`/admin/billing/reconciliation/${requestId}/${action}`, {
        method: "POST",
        body: payload,
      }),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["admin", "reconciliation"] });
      queryClient.invalidateQueries({ queryKey: ["admin", "reconciliation-detail"] });
    },
  });
}

export function useSettleReconciliation(requestId: string | null) {
  return useReconciliationAction("settle", requestId);
}

export function useReleaseReconciliation(requestId: string | null) {
  return useReconciliationAction("release", requestId);
}

export function useKeepPendingReconciliation(requestId: string | null) {
  return useReconciliationAction("keep-pending", requestId);
}

// --- operations ------------------------------------------------------------

export type OperationsOverview = Schemas["OperationsOverviewOut"];

export function useOperationsOverview() {
  const enabled = useAdminEnabled();
  return useQuery({
    queryKey: ["admin", "operations"],
    queryFn: () => apiRequest<OperationsOverview>("/admin/operations/overview"),
    enabled,
  });
}

export function useTestAlert() {
  return useMutation({
    mutationFn: () => apiRequest<Record<string, unknown>>("/admin/alerts/test", { method: "POST" }),
  });
}

export function useEvaluateAlerts() {
  return useMutation({
    mutationFn: () => apiRequest<Record<string, unknown>>("/admin/alerts/evaluate", { method: "POST" }),
  });
}
