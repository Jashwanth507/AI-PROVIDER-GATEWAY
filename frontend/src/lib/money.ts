/**
 * Decimal-safe money formatting.
 *
 * API money values arrive as decimal strings (e.g. "4985.000000"). We never
 * convert them through `Number`/float arithmetic: the integer part is grouped
 * as a BigInt and the fraction is rounded half-up as a string, so very large
 * amounts keep every digit.
 */

export type MoneyInput = string | number | bigint | null | undefined;

const CURRENCY_SYMBOLS: Record<string, string> = {
  INR: "₹",
  USD: "$",
  EUR: "€",
  GBP: "£",
};

const PLACEHOLDER = "—";

interface ParsedDecimal {
  negative: boolean;
  integer: string;
  fraction: string;
}

function parseDecimal(value: MoneyInput): ParsedDecimal | null {
  if (value === null || value === undefined) return null;
  let text: string;
  if (typeof value === "bigint") {
    text = value.toString();
  } else if (typeof value === "number") {
    if (!Number.isFinite(value)) return null;
    text = value.toFixed(6);
  } else {
    text = value.trim();
  }
  if (!text) return null;
  const match = /^([+-]?)(\d*)(?:\.(\d*))?$/.exec(text);
  if (!match) return null;
  const integer = match[2] || "0";
  return {
    negative: match[1] === "-",
    integer,
    fraction: match[3] ?? "",
  };
}

/** Round half-up to 2 fraction digits using string arithmetic only. */
function roundToTwo(integer: string, fraction: string): { integer: string; fraction: string } {
  if (fraction.length <= 2) {
    return { integer, fraction: fraction.padEnd(2, "0") };
  }
  const kept = fraction.slice(0, 2);
  const next = fraction[2];
  if (next < "5") {
    return { integer, fraction: kept };
  }
  const scaled = BigInt(integer + kept) + 1n;
  const digits = scaled.toString().padStart(3, "0");
  return {
    integer: digits.slice(0, -2),
    fraction: digits.slice(-2),
  };
}

export function formatMoney(
  value: MoneyInput,
  currency = "INR",
  options: { showSymbol?: boolean } = {},
): string {
  const parsed = parseDecimal(value);
  if (!parsed) return PLACEHOLDER;
  let rounded = roundToTwo(parsed.integer, parsed.fraction);
  // A real but tiny amount (e.g. a 454-token request costing 0.0036) must not
  // read as 0.00: keep up to 6 significant fraction digits instead.
  if (/^0*$/.test(rounded.integer + rounded.fraction) && /[1-9]/.test(parsed.fraction)) {
    rounded = { integer: "0", fraction: parsed.fraction.slice(0, 6).replace(/0+$/, "").padEnd(2, "0") };
  }
  const integerBig = BigInt(rounded.integer);
  const locale = currency === "INR" ? "en-IN" : "en-US";
  const grouped = new Intl.NumberFormat(locale, { useGrouping: true }).format(integerBig);
  const symbol = options.showSymbol === false ? "" : CURRENCY_SYMBOLS[currency] ?? `${currency} `;
  const sign = parsed.negative && (integerBig > 0n || rounded.fraction !== "00") ? "-" : "";
  return `${sign}${symbol}${grouped}.${rounded.fraction}`;
}

/** Format a token/request count with locale grouping (no currency). */
export function formatCount(value: number | null | undefined): string {
  if (value === null || value === undefined) return PLACEHOLDER;
  return new Intl.NumberFormat("en-IN").format(value);
}

/** Short relative time such as "2m ago" for tables and cards. */
export function timeAgo(iso: string, now: Date = new Date()): string {
  const then = new Date(iso).getTime();
  if (Number.isNaN(then)) return PLACEHOLDER;
  const seconds = Math.max(0, Math.floor((now.getTime() - then) / 1000));
  if (seconds < 60) return `${seconds}s ago`;
  const minutes = Math.floor(seconds / 60);
  if (minutes < 60) return `${minutes}m ago`;
  const hours = Math.floor(minutes / 60);
  if (hours < 24) return `${hours}h ago`;
  return `${Math.floor(hours / 24)}d ago`;
}
