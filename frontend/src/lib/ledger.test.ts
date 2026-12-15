import { chartDomain, ledgerStats, parseAmountToMicros, sumAmounts } from "@/lib/ledger";

describe("parseAmountToMicros / sumAmounts", () => {
  it("parses decimal strings exactly", () => {
    expect(parseAmountToMicros("1.5")).toBe(1_500_000n);
    expect(parseAmountToMicros("0.000070")).toBe(70n);
    expect(parseAmountToMicros("-2.25")).toBe(-2_250_000n);
    expect(parseAmountToMicros("nope")).toBe(0n);
  });

  it("sums without float error", () => {
    expect(sumAmounts(["0.1", "0.2"])).toBe("0.300000");
    expect(sumAmounts(["0.000070", "0.000070"])).toBe("0.000140");
    expect(sumAmounts([])).toBe("0.000000");
  });
});

describe("ledgerStats", () => {
  const now = new Date(2026, 11, 15, 12, 0, 0); // 2026-12-15 local

  it("counts only settlements/debits within this month", () => {
    const stats = ledgerStats(
      [
        { transaction_type: "settlement", amount: "0.5", created_at: "2026-12-14T10:00:00Z" },
        { transaction_type: "debit", amount: "1.25", created_at: "2026-12-15T09:00:00Z" },
        { transaction_type: "reservation", amount: "9", created_at: "2026-12-15T09:00:00Z" },
        { transaction_type: "release", amount: "9", created_at: "2026-12-15T09:00:00Z" },
        { transaction_type: "credit", amount: "100", created_at: "2026-12-01T00:00:00Z" },
        { transaction_type: "settlement", amount: "2", created_at: "2026-11-25T00:00:00Z" },
      ],
      now,
    );
    expect(stats.spendThisMonth).toBe("1.750000");
    expect(stats.chargedRequests).toBe(1);
    expect(stats.entriesConsidered).toBe(6);
  });

  it("builds a 7-day series with exact daily sums", () => {
    const stats = ledgerStats(
      [
        { transaction_type: "settlement", amount: "0.25", created_at: "2026-12-15T08:00:00Z" },
        { transaction_type: "settlement", amount: "0.75", created_at: "2026-12-09T08:00:00Z" },
        { transaction_type: "settlement", amount: "5", created_at: "2026-12-01T08:00:00Z" },
      ],
      now,
    );
    expect(stats.daily).toHaveLength(7);
    const today = stats.daily[6];
    expect(today.amount).toBe("0.250000");
    const firstDayOfRange = stats.daily[0];
    expect(firstDayOfRange.amount).toBe("0.750000");
    // The 2026-12-01 entry is outside the 7-day window.
    expect(stats.daily.reduce((total, day) => total + day.micros, 0n)).toBe(1_000_000n);
  });

  it("handles no entries", () => {
    const stats = ledgerStats([], now);
    expect(stats.spendThisMonth).toBe("0.000000");
    expect(stats.chargedRequests).toBe(0);
    expect(stats.daily.every((day) => day.amount === "0.000000")).toBe(true);
  });
});

describe("chartDomain", () => {
  it("uses a unit domain for empty or all-zero series", () => {
    expect(chartDomain([])).toEqual([0, 1]);
    expect(chartDomain([0, 0, 0])).toEqual([0, 1]);
  });

  it("adds headroom above the largest value", () => {
    const [, top] = chartDomain([0, 2, 10]);
    expect(top).toBeCloseTo(11.5);
  });
});
