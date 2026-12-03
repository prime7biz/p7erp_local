/**
 * Internal ERP API — import everything from here: `import { api, type OrderResponse } from "@/api/client"`.
 *
 * This file only re-exports. Where things live:
 *   api/core.ts      tokens, ApiError, fetch helpers (request, requestBlob, …)
 *   api/models.ts    request/response types and small shared helpers
 *   api/<domain>.ts  API methods per area (finance, inventory, hr, sales, merch, production,
 *                    commercial, ai, platform, auth, aiChat)
 * `api` below combines every domain object, so `api.someMethod()` works as before.
 */
import { financeApi } from "@/api/finance";
import { inventoryApi } from "@/api/inventory";
import { hrApi } from "@/api/hr";
import { hrAttendanceDevicesApi } from "@/api/hrAttendanceDevices";
import { hrAttendanceOverrideApi } from "@/api/hrAttendanceOverride";
import { hrSettingsApi } from "@/api/hrSettings";
import { authApi } from "@/api/auth";
import { aiChatApi } from "@/api/aiChat";
import { merchApi } from "@/api/merch";
import { productionApi } from "@/api/production";
import { salesApi } from "@/api/sales";
import { commercialApi } from "@/api/commercial";
import { aiApi } from "@/api/ai";
import { platformApi } from "@/api/platform";
import { authorityInboxApi } from "@/api/authorityInbox";
import { authorityCutoverApi } from "@/api/authorityCutover";

export * from "@/api/models";
export { ApiError, clearAuth, getTenantId, getToken, setAuth } from "@/api/core";
export type { ListWithTotal, PaginatedRows } from "@/api/core";
export { financeApi } from "@/api/finance";
export { inventoryApi } from "@/api/inventory";
export { hrApi } from "@/api/hr";
export * from "@/api/hrAttendanceDevices";
export * from "@/api/hrAttendanceOverride";
export * from "@/api/hrSettings";
export { authApi, companyLoginApi } from "@/api/auth";
export { aiChatApi } from "@/api/aiChat";
export { merchApi } from "@/api/merch";
export { productionApi } from "@/api/production";
export { salesApi } from "@/api/sales";
export { commercialApi } from "@/api/commercial";
export { aiApi } from "@/api/ai";
export { platformApi } from "@/api/platform";
export { authorityInboxApi } from "@/api/authorityInbox";
export { authorityCutoverApi } from "@/api/authorityCutover";
export type {
  AuthorityCutoverProposal,
  AuthorityCutoverDryRunResult,
  AuthorityCutoverApplyResult,
  AuthorityCutoverRestoreResult,
} from "@/api/authorityCutover";

export const api = {
  ...financeApi,
  ...inventoryApi,
  ...hrApi,
  ...hrAttendanceDevicesApi,
  ...hrAttendanceOverrideApi,
  ...hrSettingsApi,
  ...authApi,
  ...aiChatApi,
  ...merchApi,
  ...productionApi,
  ...salesApi,
  ...commercialApi,
  ...aiApi,
  ...platformApi,
  ...authorityInboxApi,
  ...authorityCutoverApi,
};
