/** Hooks for admin management APIs added with the admin console. */

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { apiRequest, type Schemas } from "@/api/client";
import { useAuth } from "@/auth/auth-context";

export type AdminUser = Schemas["AdminUserOut"];
export type AdminTenant = Schemas["AdminTenantOut"];
export type AdminTenantDetail = Schemas["AdminTenantDetailOut"];
export type RoutingConfig = Schemas["RoutingConfigOut"];
export type RoutingUpdateRequest = Schemas["RoutingUpdateRequest"];
export type AuditLog = Schemas["AuditLogOut"];
export type AdminWebhook = Schemas["AdminWebhookOut"];
export type AdminWebhookDelivery = Schemas["AdminWebhookDeliveryOut"];

export interface AuditFilters {
  actor?: string;
  action?: string;
  target_type?: string;
  start?: string;
  end?: string;
}

function qs(params: Record<string, string | number | undefined>): string {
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

export function useAdminUsers(search = "", limit = 50, offset = 0) {
  const enabled = useAdminEnabled();
  return useQuery({
    queryKey: ["admin-users", search, limit, offset],
    queryFn: () => apiRequest<AdminUser[]>(`/admin/users${qs({ search, limit, offset })}`),
    enabled,
  });
}

export function useAdminTenants(search = "", limit = 50, offset = 0) {
  const enabled = useAdminEnabled();
  return useQuery({
    queryKey: ["admin-tenants", search, limit, offset],
    queryFn: () => apiRequest<AdminTenant[]>(`/admin/tenants${qs({ search, limit, offset })}`),
    enabled,
  });
}

export function useAdminTenantDetail(tenantId: string | null) {
  const enabled = useAdminEnabled();
  return useQuery({
    queryKey: ["admin-tenant-detail", tenantId],
    queryFn: () => apiRequest<AdminTenantDetail>(`/admin/tenants/${tenantId}`),
    enabled: enabled && Boolean(tenantId),
  });
}

export function useUpdateTenantStatus() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: ({ tenantId, status }: { tenantId: string; status: "active" | "suspended" }) =>
      apiRequest<AdminTenant>(`/admin/tenants/${tenantId}`, { method: "PATCH", body: { status } }),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["admin-tenants"] });
      queryClient.invalidateQueries({ queryKey: ["admin-tenant-detail"] });
      queryClient.invalidateQueries({ queryKey: ["admin", "audit-logs"] });
    },
  });
}

export function useRoutingConfig() {
  const enabled = useAdminEnabled();
  return useQuery({
    queryKey: ["admin-routing"],
    queryFn: () => apiRequest<RoutingConfig>("/admin/routing"),
    enabled,
  });
}

export function useUpdateRouting() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (payload: RoutingUpdateRequest) =>
      apiRequest<RoutingConfig>("/admin/routing", { method: "PUT", body: payload }),
    onSuccess: (data) => {
      queryClient.setQueryData(["admin-routing"], data);
      queryClient.invalidateQueries({ queryKey: ["admin", "audit-logs"] });
    },
  });
}

export function useAuditLogs(filters: AuditFilters = {}, limit = 50, offset = 0) {
  const enabled = useAdminEnabled();
  return useQuery({
    queryKey: ["admin", "audit-logs", filters, limit, offset],
    queryFn: () =>
      apiRequest<AuditLog[]>(
        `/admin/audit-logs${qs({ ...filters, limit, offset })}`,
      ),
    enabled,
  });
}

export function useAdminWebhooks(limit = 50, offset = 0) {
  const enabled = useAdminEnabled();
  return useQuery({
    queryKey: ["admin-webhooks", limit, offset],
    queryFn: () => apiRequest<AdminWebhook[]>(`/admin/webhooks${qs({ limit, offset })}`),
    enabled,
  });
}

export function useAdminWebhookDeliveries(limit = 50, offset = 0) {
  const enabled = useAdminEnabled();
  return useQuery({
    queryKey: ["admin-webhook-deliveries", limit, offset],
    queryFn: () =>
      apiRequest<AdminWebhookDelivery[]>(`/admin/webhook-deliveries${qs({ limit, offset })}`),
    enabled,
  });
}

export interface ProviderBalance {
  provider: string;
  currency: string;
  balance: string | null;
  reserved: string | null;
  estimated: boolean;
  starting_credit: string | null;
  provider_cost: string;
  user_revenue: string;
  margin: string;
  low_balance_threshold: string;
  low_balance: boolean;
  fetched_at: string;
}

export function useProviderBalance() {
  const enabled = useAdminEnabled();
  return useQuery({
    queryKey: ["admin", "provider-balance"],
    queryFn: () => apiRequest<ProviderBalance>("/admin/provider-balance"),
    enabled,
    refetchInterval: 60_000,
  });
}
