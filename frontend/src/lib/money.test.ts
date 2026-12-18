import { formatCount, formatMoney, timeAgo } from "@/lib/money";

describe("formatMoney", () => {
  it("shows tiny non-zero charges instead of rounding them to 0.00", () => {
    expect(formatMoney("0.003632", "INR")).toBe("₹0.003632");
    expect(formatMoney("0.004500", "INR")).toBe("₹0.0045");
    expect(formatMoney("-0.0012", "INR")).toBe("-₹0.0012");
    expect(formatMoney("0.000000", "INR")).toBe("₹0.00");
    expect(formatMoney("0.005", "INR")).toBe("₹0.01");
  });

  it("formats INR with Indian digit grouping", () => {
    expect(formatMoney("1234567.891")).toBe("₹12,34,567.89");
  });

  it("formats zero", () => {
    expect(formatMoney("0")).toBe("₹0.00");
  });

  it("keeps a negative sign", () => {
    expect(formatMoney("-5.5")).toBe("-₹5.50");
  });

  it("renders a placeholder for null/invalid input", () => {
    expect(formatMoney(null)).toBe("—");
    expect(formatMoney("not-a-number")).toBe("—");
  });

  it("rounds half-up using string arithmetic", () => {
    expect(formatMoney("0.005")).toBe("₹0.01");
    expect(formatMoney("999.999")).toBe("₹1,000.00");
    expect(formatMoney("1.004")).toBe("₹1.00");
  });

  it("preserves every digit of very large decimals (no float rounding)", () => {
    const formatted = formatMoney("12345678901234567890.12");
    expect(formatted.replace(/[^\d]/g, "")).toBe("1234567890123456789012");
    expect(formatted.startsWith("₹1,")).toBe(true);
  });

  it("supports other currencies", () => {
    expect(formatMoney(5, "USD")).toBe("$5.00");
    expect(formatMoney("19.5", "EUR")).toBe("€19.50");
    expect(formatMoney("19.5", "XYZ")).toBe("XYZ 19.50");
  });

  it("can hide the currency symbol", () => {
    expect(formatMoney("12.5", "INR", { showSymbol: false })).toBe("12.50");
  });
});

describe("formatCount", () => {
  it("groups counts", () => {
    expect(formatCount(1234567)).toBe("12,34,567");
    expect(formatCount(null)).toBe("—");
  });
});

describe("timeAgo", () => {
  const now = new Date("2026-12-15T12:00:00Z");
  it("formats recent times", () => {
    expect(timeAgo("2026-12-15T11:59:30Z", now)).toBe("30s ago");
    expect(timeAgo("2026-12-15T11:50:00Z", now)).toBe("10m ago");
    expect(timeAgo("2026-12-15T09:00:00Z", now)).toBe("3h ago");
    expect(timeAgo("2026-12-13T12:00:00Z", now)).toBe("2d ago");
  });
});
