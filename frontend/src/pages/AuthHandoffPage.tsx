import { useEffect, useState } from "react";
import { Helmet } from "react-helmet-async";
import { Link, useNavigate } from "react-router-dom";
import { authApi } from "@/api/auth";
import { setAuth } from "@/api/core";
import { useAuth } from "@/context/AuthContext";
import { parseHandoffCodeFromHash } from "@/lib/companyLogin";
import { logApiError } from "@/utils/logApiError";
import { AlertCircle } from "lucide-react";

/**
 * Receives a one-time handoff code in the URL fragment, redeems it on this company host,
 * then lands in the app. Fragment is cleared immediately so the code is not referrer-leaked.
 */
export function AuthHandoffPage() {
  const navigate = useNavigate();
  const { refetch } = useAuth();
  const [error, setError] = useState("");

  useEffect(() => {
    const code = parseHandoffCodeFromHash(window.location.hash);
    // Clear fragment before any network work so refresh / referrer cannot reuse it.
    try {
      window.history.replaceState(null, "", `${window.location.pathname}${window.location.search}`);
    } catch {
      /* ignore */
    }

    if (!code) {
      navigate("/login", { replace: true });
      return;
    }

    let cancelled = false;
    (async () => {
      try {
        const res = await authApi.redeemHandoff(code);
        if (cancelled) return;
        const tid = res.tenant_id ?? 0;
        if (!res.access_token || !tid) {
          navigate("/login", { replace: true });
          return;
        }
        setAuth(res.access_token, tid);
        const me = await refetch();
        if (cancelled) return;
        const grants = (me?.module_grants || []).map((g) => String(g).toLowerCase());
        const onlyEss =
          me?.authority_classes_enabled === true &&
          grants.includes("ess") &&
          !grants.includes("hr") &&
          !me?.is_tenant_super_admin;
        navigate(onlyEss ? "/app/hr/my" : "/app", { replace: true });
      } catch (e) {
        logApiError("AuthHandoffPage.redeem", e);
        if (!cancelled) {
          setError(e instanceof Error ? e.message : "Sign-in link expired. Please sign in again.");
          navigate("/login?reason=session_expired", { replace: true });
        }
      }
    })();

    return () => {
      cancelled = true;
    };
  }, [navigate, refetch]);

  return (
    <div className="min-h-screen flex items-center justify-center bg-gradient-to-b from-surface-subtle to-surface-raised px-6">
      <Helmet>
        <meta name="robots" content="noindex, nofollow" />
        <meta name="referrer" content="no-referrer" />
        <meta httpEquiv="Cache-Control" content="no-store" />
        <title>Signing in… – Prime7 ERP</title>
      </Helmet>
      <div className="w-full max-w-sm text-center space-y-4">
        <img src="/images/logo.png" alt="Prime7 ERP" className="h-10 w-auto mx-auto" />
        {error ? (
          <div className="flex items-start gap-2 rounded-lg border border-status-danger/20 bg-status-danger-subtle px-4 py-3 text-sm text-status-danger-foreground text-left">
            <AlertCircle className="h-4 w-4 shrink-0 mt-0.5" />
            <span>
              {error}{" "}
              <Link to="/login" className="underline font-medium">
                Back to sign in
              </Link>
            </span>
          </div>
        ) : (
          <p className="text-sm text-text-secondary">Signing you in to your company workspace…</p>
        )}
      </div>
    </div>
  );
}
