/** Payload for the playground's one-click temporary API key. */

export interface TemporaryKeyPayload {
  name: string;
  scopes: string[];
  expires_at: string;
}

export const TEMPORARY_KEY_TTL_MS = 24 * 60 * 60 * 1000;

export function temporaryKeyPayload(now: Date = new Date()): TemporaryKeyPayload {
  const stamp = now.toISOString().slice(0, 16).replace(/[:T]/g, "-");
  return {
    name: `playground-${stamp}`,
    scopes: ["models:read", "gateway:invoke"],
    expires_at: new Date(now.getTime() + TEMPORARY_KEY_TTL_MS).toISOString(),
  };
}
