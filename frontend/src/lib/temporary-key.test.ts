import { TEMPORARY_KEY_TTL_MS, temporaryKeyPayload } from "@/lib/temporary-key";

describe("temporaryKeyPayload", () => {
  const now = new Date("2026-12-15T12:34:56.000Z");

  it("builds a 24h key with both gateway scopes", () => {
    const payload = temporaryKeyPayload(now);
    expect(payload.scopes).toEqual(["models:read", "gateway:invoke"]);
    expect(new Date(payload.expires_at).getTime() - now.getTime()).toBe(TEMPORARY_KEY_TTL_MS);
  });

  it("names the key by minute so repeated clicks stay distinguishable", () => {
    expect(temporaryKeyPayload(now).name).toBe("playground-2026-12-15-12-34");
    const later = new Date(now.getTime() + 60_000);
    expect(temporaryKeyPayload(later).name).not.toBe(temporaryKeyPayload(now).name);
  });

  it("never includes secret material", () => {
    const payload = temporaryKeyPayload(now);
    expect(JSON.stringify(payload)).not.toContain("aig_live_");
  });
});
