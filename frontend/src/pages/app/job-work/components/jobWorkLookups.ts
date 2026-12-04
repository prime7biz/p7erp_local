/**
 * RemoteSearchSelect helpers backed by /api/v1/job-work/lookups/* (production.access).
 */
import {
  jobWorkApi,
  jobWorkLookupLabel,
  type JobWorkAccountLookupKind,
  type JobWorkLookupOption,
} from "@/api/jobWork";
import type { RemoteSelectOption } from "@/components/app/RemoteSearchSelect";
import { logApiError } from "@/utils/logApiError";

function toOptions(rows: JobWorkLookupOption[]): RemoteSelectOption<JobWorkLookupOption>[] {
  return rows.map((r) => ({ value: r.id, label: jobWorkLookupLabel(r), meta: r }));
}

async function pageFromLookup(
  fetchFn: (params: {
    q?: string;
    limit?: number;
    offset?: number;
    id?: number;
  }) => Promise<{ rows: JobWorkLookupOption[]; total: number | null }>,
  query: string,
  page: number,
  pageSize: number,
  logKey: string,
): Promise<{ options: RemoteSelectOption<JobWorkLookupOption>[]; total: number }> {
  try {
    const res = await fetchFn({
      q: query || undefined,
      limit: pageSize,
      offset: (page - 1) * pageSize,
    });
    return {
      options: toOptions(res.rows),
      total: res.total ?? res.rows.length,
    };
  } catch (e) {
    logApiError(logKey, e);
    return { options: [], total: 0 };
  }
}

async function hydrateFromLookup(
  fetchFn: (params: { id?: number; limit?: number }) => Promise<{ rows: JobWorkLookupOption[]; total: number | null }>,
  id: number,
  logKey: string,
): Promise<RemoteSelectOption<JobWorkLookupOption> | null> {
  try {
    const res = await fetchFn({ id, limit: 1 });
    const row = res.rows.find((r) => r.id === id) ?? res.rows[0];
    return row ? { value: row.id, label: jobWorkLookupLabel(row), meta: row } : null;
  } catch (e) {
    logApiError(logKey, e);
    return null;
  }
}

export function fetchJobWorkCustomerPage(query: string, page: number, pageSize: number) {
  return pageFromLookup(jobWorkApi.lookupCustomers, query, page, pageSize, "jobWorkLookups.customers");
}

export function hydrateJobWorkCustomer(id: number) {
  return hydrateFromLookup(jobWorkApi.lookupCustomers, id, "jobWorkLookups.hydrateCustomer");
}

export function fetchJobWorkItemPage(query: string, page: number, pageSize: number) {
  return pageFromLookup(jobWorkApi.lookupItems, query, page, pageSize, "jobWorkLookups.items");
}

export function hydrateJobWorkItem(id: number) {
  return hydrateFromLookup(jobWorkApi.lookupItems, id, "jobWorkLookups.hydrateItem");
}

export function fetchJobWorkStylePage(query: string, page: number, pageSize: number) {
  return pageFromLookup(jobWorkApi.lookupStyles, query, page, pageSize, "jobWorkLookups.styles");
}

export function hydrateJobWorkStyle(id: number) {
  return hydrateFromLookup(jobWorkApi.lookupStyles, id, "jobWorkLookups.hydrateStyle");
}

export function fetchJobWorkCostCenterPage(query: string, page: number, pageSize: number) {
  return pageFromLookup(jobWorkApi.lookupCostCenters, query, page, pageSize, "jobWorkLookups.costCenters");
}

export function hydrateJobWorkCostCenter(id: number) {
  return hydrateFromLookup(jobWorkApi.lookupCostCenters, id, "jobWorkLookups.hydrateCostCenter");
}

export function makeAccountPageFetcher(kind: JobWorkAccountLookupKind, customerId?: number | null) {
  return (query: string, page: number, pageSize: number) =>
    pageFromLookup(
      (params) => jobWorkApi.lookupAccounts({ ...params, kind, customer_id: customerId ?? undefined }),
      query,
      page,
      pageSize,
      `jobWorkLookups.accounts.${kind}`,
    );
}

export function makeAccountHydrator(kind: JobWorkAccountLookupKind, customerId?: number | null) {
  return (id: number) =>
    hydrateFromLookup(
      (params) => jobWorkApi.lookupAccounts({ ...params, kind, customer_id: customerId ?? undefined }),
      id,
      `jobWorkLookups.hydrateAccount.${kind}`,
    );
}
