import { describe, expect, it } from "vitest";

import type { MeResponse } from "./models";
import { canBillJobWork } from "./jobWork";

function me(partial: Partial<MeResponse>): MeResponse {
  return {
    user_id: 1,
    tenant_id: 1,
    email: "t@example.com",
    username: "t",
    first_name: null,
    last_name: null,
    tenant_name: "T",
    tenant_type: "both",
    company_code: "T1",
    role_name: "staff",
    role_permissions: {},
    ...partial,
  };
}

describe("canBillJobWork", () => {
  it("allows admin and manager by role name only", () => {
    expect(canBillJobWork(me({ role_name: "admin", role_permissions: {} }))).toBe(true);
    expect(canBillJobWork(me({ role_name: "manager", role_permissions: {} }))).toBe(true);
  });

  it("allows only exact job_work.bill true (no * / job_work.* wildcards)", () => {
    expect(canBillJobWork(me({ role_permissions: { "job_work.bill": true } }))).toBe(true);
    expect(canBillJobWork(me({ role_permissions: { "*": true } }))).toBe(false);
    expect(canBillJobWork(me({ role_permissions: { "job_work.*": true } }))).toBe(false);
    expect(canBillJobWork(me({ role_permissions: { "job_work.bill": "true" } }))).toBe(false);
    expect(canBillJobWork(me({ role_name: "super_admin", role_permissions: {} }))).toBe(false);
    expect(canBillJobWork(null)).toBe(false);
  });
});
