import { useQuery } from "@tanstack/react-query";

import { apiRequest } from "@/api/client";
import { useAuth } from "@/auth/auth-context";

export interface CurrencyAmount {
  currency: string;
  total: string;
}

export interface UsageSummary {
  start: string;
  end: string;
  total_requests: number;
  successful_requests: number;
  failed_requests: number;
  success_rate: number | null;
  input_tokens: number;
  output_tokens: number;
  total_tokens: number;
  average_latency_ms: number | null;
  charges_by_currency: CurrencyAmount[];
  models: {
    model_name: string | null;
    requests: number;
    failed_requests: number;
    success_rate: number | null;
    total_tokens: number;
    average_latency_ms: number | null;
    charges_by_currency: CurrencyAmount[];
  }[];
  daily: {
    date: string;
    requests: number;
    failed_requests: number;
    total_tokens: number;
    charges_by_currency: CurrencyAmount[];
  }[];
  errors_by_type: { error_type: string; count: number }[];
  recent_requests: {
    request_id: string;
    created_at: string;
    model_name: string | null;
    provider_name: string | null;
    status_code: number;
    stream_status: string | null;
    latency_ms: number;
    error_type: string | null;
    developer_charge: string | null;
    currency: string | null;
  }[];
}

/** Workspace usage summary (dashboard JWT; tenant-scoped on the server). */
export function useUsageSummary(days: number) {
  const { status } = useAuth();
  return useQuery({
    queryKey: ["usage-summary", days],
    queryFn: () => apiRequest<UsageSummary>(`/usage/summary?days=${days}`),
    enabled: status === "authenticated",
    staleTime: 30_000,
  });
}

/** Sum of charges in one currency (defaults to the first listed). */
export function chargeIn(amounts: CurrencyAmount[], currency?: string): CurrencyAmount | null {
  if (amounts.length === 0) return null;
  return amounts.find((item) => item.currency === currency) ?? amounts[0];
}

/** Fill missing days with zeroes so the chart shows a continuous range. */
export function fillDaily(
  daily: UsageSummary["daily"],
  days: number,
  today: Date = new Date(),
): { date: string; label: string; requests: number; failed: number; tokens: number }[] {
  const byDate = new Map(daily.map((row) => [row.date, row]));
  const out = [];
  for (let offset = days - 1; offset >= 0; offset -= 1) {
    const day = new Date(Date.UTC(today.getUTCFullYear(), today.getUTCMonth(), today.getUTCDate() - offset));
    const key = day.toISOString().slice(0, 10);
    const row = byDate.get(key);
    out.push({
      date: key,
      label: day.toLocaleDateString(undefined, { month: "short", day: "numeric", timeZone: "UTC" }),
      requests: row?.requests ?? 0,
      failed: row?.failed_requests ?? 0,
      tokens: row?.total_tokens ?? 0,
    });
  }
  return out;
}

export function formatCompact(value: number): string {
  return new Intl.NumberFormat(undefined, { notation: "compact", maximumFractionDigits: 1 }).format(value);
}

export function formatPercent(rate: number | null): string {
  return rate === null ? "—" : `${(rate * 100).toFixed(rate === 1 ? 0 : 1)}%`;
}
