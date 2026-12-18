import { chargeIn, fillDaily, formatPercent } from "@/hooks/use-usage";

describe("usage helpers", () => {
  it("fills missing days with zeroes over a continuous range ending today (UTC)", () => {
    const today = new Date(Date.UTC(2026, 11, 18, 12));
    const filled = fillDaily(
      [{ date: "2026-12-16", requests: 4, failed_requests: 1, total_tokens: 90, charges_by_currency: [] }],
      3,
      today,
    );
    expect(filled.map((row) => row.date)).toEqual(["2026-12-16", "2026-12-17", "2026-12-18"]);
    expect(filled[0]).toMatchObject({ requests: 4, failed: 1, tokens: 90 });
    expect(filled[1]).toMatchObject({ requests: 0, failed: 0, tokens: 0 });
  });

  it("picks the requested currency, else the first", () => {
    const amounts = [
      { currency: "USD", total: "1" },
      { currency: "INR", total: "80" },
    ];
    expect(chargeIn(amounts, "INR")).toEqual({ currency: "INR", total: "80" });
    expect(chargeIn(amounts, "EUR")).toEqual({ currency: "USD", total: "1" });
    expect(chargeIn([], "INR")).toBeNull();
  });

  it("formats rates, including unknown", () => {
    expect(formatPercent(null)).toBe("—");
    expect(formatPercent(1)).toBe("100%");
    expect(formatPercent(0.9375)).toBe("93.8%");
  });
});
