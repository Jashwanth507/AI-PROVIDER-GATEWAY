/**
 * Ledger aggregation for the user dashboard.
 *
 * Amounts are decimal strings with up to 6 fraction digits (Numeric(18,6)).
 * Sums are done in BigInt micro-units, never floats, so displayed totals are
 * exact.
 */

export interface LedgerEntry {
  transaction_type: string;
  amount: string;
  created_at: string;
}

const MICROS = 1_000_000n;

export function parseAmountToMicros(value: string): bigint {
  const match = /^([+-]?)(\d+)(?:\.(\d{0,6}))?$/.exec(value.trim());
  if (!match) return 0n;
  const fraction = (match[3] ?? "").padEnd(6, "0");
  const micros = BigInt(match[2]) * MICROS + BigInt(fraction || "0");
  return match[1] === "-" ? -micros : micros;
}

export function microsToDecimal(micros: bigint): string {
  const negative = micros < 0n;
  const abs = negative ? -micros : micros;
  const whole = abs / MICROS;
  const fraction = (abs % MICROS).toString().padStart(6, "0");
  return `${negative ? "-" : ""}${whole}.${fraction}`;
}

export function sumAmounts(values: string[]): string {
  return microsToDecimal(values.reduce((total, value) => total + parseAmountToMicros(value), 0n));
}

const SPEND_TYPES = new Set(["settlement", "debit"]);

export function isSpend(type: string): boolean {
  return SPEND_TYPES.has(type);
}

function dayKey(date: Date): string {
  const year = date.getFullYear();
  const month = String(date.getMonth() + 1).padStart(2, "0");
  const day = String(date.getDate()).padStart(2, "0");
  return `${year}-${month}-${day}`;
}

export interface DailySpend {
  date: string;
  label: string;
  micros: bigint;
  amount: string;
}

export interface LedgerStats {
  spendThisMonth: string;
  chargedRequests: number;
  daily: DailySpend[];
  entriesConsidered: number;
}

export function ledgerStats(entries: LedgerEntry[], now: Date = new Date()): LedgerStats {
  const monthStart = new Date(now.getFullYear(), now.getMonth(), 1);
  const days: DailySpend[] = [];
  for (let offset = 6; offset >= 0; offset -= 1) {
    const date = new Date(now.getFullYear(), now.getMonth(), now.getDate() - offset);
    days.push({
      date: dayKey(date),
      label: date.toLocaleDateString("en-IN", { day: "numeric", month: "short" }),
      micros: 0n,
      amount: "0.000000",
    });
  }
  const byDay = new Map(days.map((day) => [day.date, day]));

  let monthMicros = 0n;
  let chargedRequests = 0;
  for (const entry of entries) {
    if (!isSpend(entry.transaction_type)) continue;
    const created = new Date(entry.created_at);
    if (Number.isNaN(created.getTime())) continue;
    const micros = parseAmountToMicros(entry.amount);
    if (created >= monthStart) monthMicros += micros;
    if (entry.transaction_type === "settlement" && created >= monthStart) chargedRequests += 1;
    const day = byDay.get(dayKey(created));
    if (day) day.micros += micros;
  }

  for (const day of days) day.amount = microsToDecimal(day.micros);

  return {
    spendThisMonth: microsToDecimal(monthMicros),
    chargedRequests,
    daily: days,
    entriesConsidered: entries.length,
  };
}

/** Y-axis domain for the daily spend chart: never 0-height for all-zero
 *  data (which would make a tiny non-zero day fill the whole chart). */
export function chartDomain(values: number[]): [number, number] {
  const max = values.reduce((highest, value) => (value > highest ? value : highest), 0);
  return [0, max > 0 ? max * 1.15 : 1];
}
