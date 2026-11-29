/** Format a 4-dp money string for display (2 dp, thousands separators). Display only; never used for math. */
export function formatSalaryMoney(value: string | undefined): string {
  const n = Number(value ?? "0");
  if (!Number.isFinite(n)) return "0.00";
  return n.toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
}
