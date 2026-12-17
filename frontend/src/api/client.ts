/**
 * Typed API client.
 *
 * - Endpoint payloads are typed with the generated `components["schemas"]`
 *   from `types.ts` (regenerate with `npx openapi-typescript`).
 * - Adds the bearer token (held in memory, injected by the auth provider) and
 *   an `x-request-id` on every call, and surfaces the gateway request id on
 *   failures through `ApiError`.
 */

import type { components } from "@/api/types";

import { ApiError } from "@/api/errors";

export type Schemas = components["schemas"];
export type WalletOut = Schemas["WalletOut"];
export type UserResponse = Schemas["UserResponse"];
export type TokenResponse = Schemas["TokenResponse"];
export type LoginRequest = Schemas["LoginRequest"];

const configuredBase = (import.meta.env.VITE_API_BASE_URL as string | undefined) ?? "";
// Production builds never fall back to localhost.
const PRODUCTION_API_FALLBACK = "https://ai-provider-gateway-1.onrender.com";
export const API_BASE_URL: string = (
  configuredBase || (import.meta.env.DEV ? "http://127.0.0.1:8000" : PRODUCTION_API_FALLBACK)
).replace(/\/$/, "");

let authToken: string | null = null;

export function setAuthToken(token: string | null): void {
  authToken = token;
}

export function getAuthToken(): string | null {
  return authToken;
}

export function generateRequestId(): string {
  if (typeof crypto !== "undefined" && typeof crypto.randomUUID === "function") {
    return `fe-${crypto.randomUUID()}`;
  }
  return `fe-${Date.now()}-${Math.random().toString(16).slice(2)}`;
}

// --- single-flight access-token refresh -------------------------------------
// The refresh token itself is an HttpOnly cookie (never touched by JS); the
// handler renews the access token and returns it, or null when the session is
// gone. Concurrent 401s share one refresh request.
let refreshHandler: (() => Promise<string | null>) | null = null;
let refreshPromise: Promise<string | null> | null = null;

export function setRefreshHandler(handler: (() => Promise<string | null>) | null): void {
  refreshHandler = handler;
}

export function refreshAccessToken(): Promise<string | null> {
  if (!refreshHandler) return Promise.resolve(null);
  if (!refreshPromise) {
    refreshPromise = refreshHandler().finally(() => {
      refreshPromise = null;
    });
  }
  return refreshPromise;
}

function isRefreshable(path: string): boolean {
  return !path.startsWith("/auth/");
}

export interface RequestOptions {
  method?: "GET" | "POST" | "PATCH" | "PUT" | "DELETE";
  body?: unknown;
  headers?: Record<string, string>;
  signal?: AbortSignal;
  /** Override the ambient token (used by the login call itself). */
  token?: string | null;
  /** Internal: set after one refresh attempt to prevent retry loops. */
  _retried?: boolean;
}

export async function apiRequest<T>(path: string, options: RequestOptions = {}): Promise<T> {
  const { method = "GET", body, headers = {}, signal, token = authToken } = options;
  const requestId = generateRequestId();

  const finalHeaders: Record<string, string> = { "x-request-id": requestId, ...headers };
  if (body !== undefined) finalHeaders["Content-Type"] = "application/json";
  if (token) finalHeaders.Authorization = `Bearer ${token}`;

  let response: Response;
  try {
    response = await fetch(`${API_BASE_URL}${path}`, {
      method,
      headers: finalHeaders,
      body: body !== undefined ? JSON.stringify(body) : undefined,
      signal,
      // Required for the HttpOnly refresh cookie on cross-origin requests.
      credentials: "include",
    });
  } catch (error) {
    if (error instanceof DOMException && error.name === "AbortError") throw error;
    throw new ApiError("Network error: could not reach the API.", { status: 0, requestId });
  }

  const headerRequestId =
    response.headers.get("x-request-id") ??
    response.headers.get("x-gateway-request-id") ??
    requestId;
  const retryAfterRaw = response.headers.get("retry-after");
  const retryAfterSeconds =
    retryAfterRaw && /^\d+$/.test(retryAfterRaw) ? Number(retryAfterRaw) : undefined;

  if (response.status === 204) return undefined as T;

  const text = await response.text();
  let payload: unknown;
  if (text) {
    try {
      payload = JSON.parse(text);
    } catch {
      payload = text;
    }
  }

  if (!response.ok) {
    // Expired access token: refresh once (shared across concurrent calls)
    // and retry the original request exactly once.
    if (response.status === 401 && !options._retried && isRefreshable(path)) {
      const refreshed = await refreshAccessToken();
      if (refreshed) {
        return apiRequest<T>(path, { ...options, token: refreshed, _retried: true });
      }
    }
    const envelope = payload as
      | {
          error?: { message?: string; code?: string };
          detail?: unknown;
          request_id?: string;
        }
      | undefined;
    let message = envelope?.error?.message;
    if (!message && typeof envelope?.detail === "string") message = envelope.detail;
    if (!message && Array.isArray(envelope?.detail)) {
      message = "Validation error: check the submitted fields.";
    }
    throw new ApiError(message ?? `Request failed with HTTP ${response.status}`, {
      status: response.status,
      code: envelope?.error?.code,
      requestId: envelope?.request_id ?? headerRequestId,
      retryAfterSeconds,
      details: envelope?.detail,
    });
  }

  return payload as T;
}
