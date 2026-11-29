import { describe, expect, it } from "vitest";
import { draftRowsFrom, firstOfNextMonth, rowTotal, validateDraft, type DraftRow } from "./wageScheduleLogic";

const CODES = ["W-G1", "W-G2", "W-G3", "W-G4"];

function row(code: string, basic: number, extras: number[] = [1000, 500, 300, 0]): DraftRow {
  const house = extras[0] ?? 0;
  const medical = extras[1] ?? 0;
  const transport = extras[2] ?? 0;
  const food = extras[3] ?? 0;
  const gross = basic + house + medical + transport + food;
  return {
    rate_code: code,
    basic: String(basic),
    house_rent: String(house),
    medical: String(medical),
    transport: String(transport),
    food: String(food),
    gross: String(gross),
    other_allowance: "0",
  };
}

type FourRows = [DraftRow, DraftRow, DraftRow, DraftRow];

function goodRows(): FourRows {
  return [row("W-G1", 12000), row("W-G2", 9000), row("W-G3", 8000), row("W-G4", 7000)];
}

describe("validateDraft", () => {
  it("accepts a schedule whose figures add up, is ordered and starts on the 1st", () => {
    expect(validateDraft(goodRows(), CODES, "2026-12-01", "Circular 12/2026")).toEqual([]);
  });

  it("refuses a gross that does not match the parts", () => {
    const rows = goodRows();
    rows[1] = { ...rows[1], gross: "9999" };
    const errors = validateDraft(rows, CODES, "2026-12-01", "Circular 12/2026");
    expect(errors.some((e) => e.startsWith("W-G2: basic + allowances"))).toBe(true);
  });

  it("refuses a Grade 2 that pays more than Grade 1", () => {
    const rows = goodRows();
    rows[1] = row("W-G2", 13000);
    const errors = validateDraft(rows, CODES, "2026-12-01", "Circular 12/2026");
    expect(errors).toContain("W-G2 must not pay more than W-G1 (grades go down as the number goes up).");
  });

  it("refuses a mid-month effective date", () => {
    const errors = validateDraft(goodRows(), CODES, "2026-12-15", "Circular 12/2026");
    expect(errors).toContain("The effective date must be the 1st of a month.");
  });

  it("refuses a date before the Gazette start", () => {
    const errors = validateDraft(goodRows(), CODES, "2023-11-01", "Circular 12/2026");
    expect(errors.some((e) => e.startsWith("The effective date cannot be before"))).toBe(true);
  });

  it("lists missing grades and needs a circular reference", () => {
    const errors = validateDraft(goodRows().slice(0, 3), CODES, "2026-12-01", "");
    expect(errors).toContain("Missing grade(s): W-G4");
    expect(errors.some((e) => e.startsWith("Enter the circular"))).toBe(true);
  });

  it("refuses a zero basic", () => {
    const rows = goodRows();
    rows[3] = { ...row("W-G4", 0, [0, 0, 0, 0]) };
    expect(validateDraft(rows, CODES, "2026-12-01", "Circular 12/2026")).toContain("W-G4: basic must be more than 0.");
  });
});

describe("helpers", () => {
  it("computes the row total including other allowance", () => {
    const r = { ...row("W-G1", 100, [10, 20, 30, 40]), other_allowance: "5" };
    expect(rowTotal(r)).toBe(205);
  });

  it("returns null while a figure is missing", () => {
    expect(rowTotal({ ...row("W-G1", 100), basic: "" })).toBeNull();
  });

  it("copies rates into draft rows sorted by grade code", () => {
    const rows = draftRowsFrom([
      { id: 2, rate_code: "W-G2", schedule_class: "WORKER", employment_stage: "REGULAR", grade_code: "W-G2", designation_scope: [], basic: "1", house_rent: "0", medical: "0", transport: "0", food: "0", gross: "1", apprentice_months: null, source_page: "p" },
      { id: 1, rate_code: "W-G1", schedule_class: "WORKER", employment_stage: "REGULAR", grade_code: "W-G1", designation_scope: [], basic: "2", house_rent: "0", medical: "0", transport: "0", food: "0", other_allowance: "0", gross: "2", apprentice_months: null, source_page: "p" },
    ]);
    expect(rows.map((r) => r.rate_code)).toEqual(["W-G1", "W-G2"]);
    expect(rows[1]?.other_allowance).toBe("0");
  });

  it("suggests the first day of the next month", () => {
    expect(firstOfNextMonth("2026-11-29")).toBe("2026-12-01");
    expect(firstOfNextMonth("2026-12-31")).toBe("2027-01-01");
  });
});
