import { useEffect, useState } from "react";
import { companyLoginApi, type SubdomainResolveResponse } from "@/api/auth";
import { isLikelyCompanyLoginHost } from "@/lib/companyLogin";
import { logApiError } from "@/utils/logApiError";

export type CompanyHostResolveState =
  | { status: "idle" | "checking" | "apex" | "unknown" }
  | { status: "resolved"; branding: SubdomainResolveResponse };

let cached: CompanyHostResolveState | null = null;
let inflight: Promise<CompanyHostResolveState> | null = null;

async function resolveOnce(): Promise<CompanyHostResolveState> {
  if (typeof window === "undefined") return { status: "apex" };
  if (!isLikelyCompanyLoginHost(window.location.hostname)) return { status: "apex" };
  try {
    const branding = await companyLoginApi.resolveSubdomain();
    return { status: "resolved", branding };
  } catch (e) {
    logApiError("useCompanyHostResolve", e);
    // Kill-switch off or unknown slug → identical 404; do not treat as company shell.
    return { status: "unknown" };
  }
}

/** Shared resolve for the current Host (branding + marketing strip). */
export function useCompanyHostResolve(): CompanyHostResolveState {
  const [state, setState] = useState<CompanyHostResolveState>(
    () => cached ?? { status: typeof window !== "undefined" && isLikelyCompanyLoginHost(window.location.hostname) ? "checking" : "apex" },
  );

  useEffect(() => {
    let cancelled = false;
    if (cached) {
      setState(cached);
      return;
    }
    if (!inflight) {
      inflight = resolveOnce().then((next) => {
        cached = next;
        inflight = null;
        return next;
      });
    }
    void inflight.then((next) => {
      if (!cancelled) setState(next);
    });
    return () => {
      cancelled = true;
    };
  }, []);

  return state;
}

/** Test helper — reset module cache between vitest cases if needed. */
export function __resetCompanyHostResolveCacheForTests(): void {
  cached = null;
  inflight = null;
}
