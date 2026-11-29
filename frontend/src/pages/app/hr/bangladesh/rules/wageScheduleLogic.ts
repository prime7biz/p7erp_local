/**
 * Pure logic for the new wage schedule form (HR figures from the circular).
 * Mirrors backend/app/modules/hr_localization/wage_schedule_service.py. The server validates again and
 * always has the final say; these checks only give HR the problem before a request is sent.
 */
import type { BdWageRate, WageScheduleRateRow } from "@/api/hrBangladesh";

export const FIRST_ALLOWED_DATE = "2023-12-01";
const MONEY_FIELDS = ["basic", "house_rent", "medical", "transport", "food"] as const;
const GRADE = /^(W|E)-G([1-4])$/;
const EPSILON = 0.005;

export interface DraftRow extends WageScheduleRateRow {
  /** Copied from the source schedule. HR does not type it here. */
  other_allowance: string;
}

export function draftRowsFrom(rates: BdWageRate[]): DraftRow[] {
  return [...rates]
    .sort((a, b) => a.rate_code.localeCompare(b.rate_code))
    .map((r) => ({
      rate_code: r.rate_code,
      basic: r.basic,
      house_rent: r.house_rent,
      medical: r.medical,
      transport: r.transport,
      food: r.food,
      gross: r.gross,
      other_allowance: r.other_allowance ?? "0",
    }));
}

/** Parse a typed figure. Empty or not a finite number gives null. */
export function parseFigure(value: string): number | null {
  const trimmed = value.trim();
  if (trimmed === "") return null;
  const n = Number(trimmed);
  return Number.isFinite(n) ? n : null;
}

/** basic + house rent + medical + transport + food + other allowance, or null while a figure is missing. */
export function rowTotal(row: DraftRow): number | null {
  const parts = [...MONEY_FIELDS.map((f) => parseFigure(row[f])), parseFigure(row.other_allowance)];
  if (parts.some((p) => p === null)) return null;
  return (parts as number[]).reduce((sum, p) => sum + p, 0);
}

export function isFirstOfMonth(iso: string): boolean {
  return /^\d{4}-\d{2}-01$/.test(iso);
}

/** First day of the month after `today` (YYYY-MM-DD in, YYYY-MM-DD out). */
export function firstOfNextMonth(today: string): string {
  const parts = today.split("-").map(Number);
  const y = parts[0] ?? 1970;
  const m = parts[1] ?? 1;
  const next = m === 12 ? new Date(Date.UTC(y + 1, 0, 1)) : new Date(Date.UTC(y, m, 1));
  return next.toISOString().slice(0, 10);
}

/** Problems that stop a save. An empty list means the figures can be sent. */
export function validateDraft(rows: DraftRow[], sourceCodes: string[], effectiveFrom: string, circular: string): string[] {
  const errors: string[] = [];
  if (circular.trim().length < 3) errors.push("Enter the circular or gazette reference (at least 3 characters).");
  if (!effectiveFrom) {
    errors.push("Enter the effective date from the circular.");
  } else {
    if (!isFirstOfMonth(effectiveFrom)) errors.push("The effective date must be the 1st of a month.");
    if (effectiveFrom < FIRST_ALLOWED_DATE) errors.push(`The effective date cannot be before ${FIRST_ALLOWED_DATE}.`);
  }

  const codes = rows.map((r) => r.rate_code);
  const missing = sourceCodes.filter((c) => !codes.includes(c));
  if (missing.length) errors.push(`Missing grade(s): ${missing.join(", ")}`);

  for (const r of rows) {
    const figures = [...MONEY_FIELDS.map((f) => parseFigure(r[f])), parseFigure(r.gross)];
    if (figures.some((f) => f === null || f < 0)) {
      errors.push(`${r.rate_code}: every figure must be a number, 0 or more.`);
      continue;
    }
    if ((parseFigure(r.basic) ?? 0) <= 0) errors.push(`${r.rate_code}: basic must be more than 0.`);
    const total = rowTotal(r);
    const gross = parseFigure(r.gross) ?? 0;
    if (total !== null && Math.abs(total - gross) >= EPSILON) {
      errors.push(`${r.rate_code}: basic + allowances = ${total.toFixed(2)}, but gross entered is ${gross.toFixed(2)}.`);
    }
  }

  for (const family of ["W", "E"]) {
    const grades = rows
      .map((r) => ({ r, m: GRADE.exec(r.rate_code) }))
      .filter((x) => x.m && x.m[1] === family)
      .map((x) => ({ n: Number(x.m?.[2]), row: x.r }))
      .sort((a, b) => a.n - b.n);
    for (let i = 1; i < grades.length; i++) {
      const up = grades[i - 1];
      const down = grades[i];
      if (!up || !down) continue;
      if ((parseFigure(down.row.basic) ?? 0) > (parseFigure(up.row.basic) ?? 0) || (parseFigure(down.row.gross) ?? 0) > (parseFigure(up.row.gross) ?? 0)) {
        errors.push(`${family}-G${down.n} must not pay more than ${family}-G${up.n} (grades go down as the number goes up).`);
      }
    }
  }
  return errors;
}
