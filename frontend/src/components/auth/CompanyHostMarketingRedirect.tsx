import { Navigate, useLocation } from "react-router-dom";
import { useCompanyHostResolve } from "@/hooks/useCompanyHostResolve";
import { isCompanyHostAllowedPath } from "@/lib/companyLogin";

/**
 * When the current Host successfully resolves as a company login URL, strip marketing
 * pages to `/login`. Apex and unresolved hosts are unchanged.
 */
export function CompanyHostMarketingRedirect() {
  const location = useLocation();
  const host = useCompanyHostResolve();

  if (host.status !== "resolved") return null;
  if (isCompanyHostAllowedPath(location.pathname)) return null;
  return <Navigate to="/login" replace />;
}
