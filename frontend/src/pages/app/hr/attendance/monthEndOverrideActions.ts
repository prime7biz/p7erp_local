/** Which sheet-level actions the UI may offer (backend still enforces authority). */

export type MonthEndOverrideSheetAction =
  | "submit"
  | "check"
  | "return"
  | "recommend"
  | "class1_approve"
  | "class1_reject"
  | "activate"
  | "deactivate"
  | "refresh";

const CLASS_VERIFY = new Set(["CLASS_3", "CLASS_1", "SUPER"]);
const CLASS_RECOMMEND = new Set(["CLASS_2", "CLASS_1", "SUPER"]);
const CLASS_CLASS1 = new Set(["CLASS_1", "SUPER"]);

function normClass(raw: string | null | undefined): string {
  return (raw ?? "").trim().toUpperCase();
}

function classAllows(cls: string, allowed: Set<string>, isSuperAdmin: boolean): boolean {
  if (isSuperAdmin) return true;
  return allowed.has(cls);
}

export function monthEndOverrideLineEditable(
  status: string,
  authorityOn: boolean,
): boolean {
  const st = status.toUpperCase();
  if (authorityOn) return st === "DRAFT";
  return st === "DRAFT" || st === "ACTIVE";
}

export function visibleMonthEndOverrideSheetActions(
  sheet: { status: string; class1_approval_status?: string | null },
  authorityOn: boolean,
  authorityClass: string | null | undefined,
  isSuperAdmin: boolean,
): MonthEndOverrideSheetAction[] {
  const st = (sheet.status || "").toUpperCase();
  const cls = normClass(authorityClass);
  const c1 = (sheet.class1_approval_status || "").toUpperCase();

  if (!authorityOn) {
    const actions: MonthEndOverrideSheetAction[] = [];
    if (st === "DRAFT") {
      actions.push("activate", "refresh");
    } else if (st === "ACTIVE") {
      actions.push("deactivate", "refresh");
    }
    return actions;
  }

  const actions: MonthEndOverrideSheetAction[] = [];

  if (st === "DRAFT") {
    actions.push("submit", "refresh");
  }
  if (st === "SUBMITTED" && classAllows(cls, CLASS_VERIFY, isSuperAdmin)) {
    actions.push("check", "return");
  }
  if (st === "CHECKED" && classAllows(cls, CLASS_RECOMMEND, isSuperAdmin)) {
    actions.push("recommend", "return");
  }
  if (st === "ACTIVE" && c1 === "PENDING_CLASS1" && classAllows(cls, CLASS_CLASS1, isSuperAdmin)) {
    actions.push("class1_approve", "class1_reject");
  }
  if (st === "ACTIVE" && (c1 === "APPROVED" || !sheet.class1_approval_status)) {
    actions.push("deactivate");
  }

  return actions;
}

export function monthEndOverrideActionNeedsReason(action: MonthEndOverrideSheetAction): boolean {
  return (
    action === "submit" ||
    action === "return" ||
    action === "class1_reject" ||
    action === "activate" ||
    action === "deactivate"
  );
}