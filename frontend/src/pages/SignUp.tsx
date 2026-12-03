import { useEffect, useMemo, useRef, useState } from "react";
import { useNavigate, Link, useSearchParams } from "react-router-dom";
import { useTranslation } from "react-i18next";
import "@/i18n";
import { LanguageSwitcher } from "@/i18n/LanguageSwitcher";
import { api, setAuth } from "@/api/client";
import type { TenantType } from "@/api/client";
import { companyLoginApi, type SubdomainCheckStatus } from "@/api/auth";
import { getLegalPack, type LegalPackResponse } from "@/api/freemium";
import { phonePlaceholder } from "@/lib/phoneHints";
import {
  applyHandoffIfPresent,
  companyLoginBaseDomain,
  isValidLoginSlugFormat,
  normalizeLoginSlug,
  suggestSlugFromCompanyName,
} from "@/lib/companyLogin";
import { logApiError } from "@/utils/logApiError";
import { PasswordFieldInput } from "@/components/auth/PasswordFieldInput";
import {
  User,
  Mail,
  ArrowLeft,
  Building2,
  Factory,
  BarChart3,
  Shield,
  Cpu,
  CheckCircle,
  Copy,
  Phone,
  FileCheck,
  Clock,
} from "lucide-react";
import { CURRENT_LEGAL_ACCEPTANCE_VERSION } from "@/data/legal/acceptance";

function parseTenantType(raw: string | null): TenantType | null {
  if (raw === "buying_house" || raw === "manufacturer" || raw === "both") return raw;
  return null;
}

const legalDocumentLinks = [
  { to: "/legal/terms", label: "Terms" },
  { to: "/legal/privacy", label: "Privacy" },
  { to: "/legal/dpa", label: "DPA" },
  { to: "/legal/ai-disclaimer", label: "AI disclaimer" },
  { to: "/legal/sla", label: "SLA" },
  { to: "/legal/security-compliance", label: "Security" },
  { to: "/trust-center", label: "Trust Center" },
] as const;

export function SignUp() {
  const [searchParams] = useSearchParams();
  const planFromQuery = searchParams.get("plan");
  const typeFromQuery = useMemo(() => parseTenantType(searchParams.get("tenant_type")), [searchParams]);

  const [companyName, setCompanyName] = useState("");
  const [loginSlug, setLoginSlug] = useState("");
  const [slugTouched, setSlugTouched] = useState(false);
  const [slugStatus, setSlugStatus] = useState<SubdomainCheckStatus | "checking" | null>(null);
  const [slugSuggestions, setSlugSuggestions] = useState<string[]>([]);
  /** When kill-switch is off, check returns invalid for well-formed slugs — hide slug UI. */
  const [slugFeatureOff, setSlugFeatureOff] = useState(false);
  const slugCheckSeq = useRef(0);
  const [firstName, setFirstName] = useState("");
  const [lastName, setLastName] = useState("");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [phone, setPhone] = useState("");
  const [address, setAddress] = useState("");
  const [country, setCountry] = useState("BD");
  const [businessType, setBusinessType] = useState<TenantType>(typeFromQuery || "both");
  const { t } = useTranslation();
  const [acceptTerms, setAcceptTerms] = useState(false);
  const [acceptPrivacy, setAcceptPrivacy] = useState(false);
  const [acceptAi, setAcceptAi] = useState(false);
  const [acceptDpa, setAcceptDpa] = useState(false);
  const [pack, setPack] = useState<LegalPackResponse | null>(null);
  const [packState, setPackState] = useState<"idle" | "loading" | "ready" | "error">("idle");
  const acceptedLegalTerms = acceptTerms && acceptPrivacy && acceptAi;
  const packBlocked = Boolean(pack?.signup_blocked);
  // DPA is clicked-to-accept only when the API says so; otherwise it is link/download only.
  const dpaAcceptOnline = Boolean(pack?.dpa_e_accept_allowed) && !packBlocked;
  const [error, setError] = useState("");
  const showSlugUi = Boolean(companyName.trim()) && !slugFeatureOff;
  const slugOk = !showSlugUi || slugStatus === "available";
  const loginBaseDomain = companyLoginBaseDomain();

  // Legal pack follows the company legal country (not the billing country).
  useEffect(() => {
    if (!country) {
      setPack(null);
      setPackState("idle");
      return;
    }
    let cancelled = false;
    setPackState("loading");
    getLegalPack(country)
      .then((res) => {
        if (cancelled) return;
        setPack(res);
        setPackState("ready");
        if (!res.dpa_e_accept_allowed) setAcceptDpa(false);
      })
      .catch(() => {
        if (cancelled) return;
        setPack(null);
        setPackState("error");
      });
    return () => {
      cancelled = true;
    };
  }, [country]);

  // Auto-suggest slug from company name until the user edits it.
  useEffect(() => {
    if (slugTouched || slugFeatureOff) return;
    const suggestion = suggestSlugFromCompanyName(companyName)[0] || normalizeLoginSlug(companyName);
    setLoginSlug(suggestion);
  }, [companyName, slugTouched, slugFeatureOff]);

  // Debounced live availability check (~400ms).
  useEffect(() => {
    if (slugFeatureOff || !companyName.trim()) {
      setSlugStatus(null);
      setSlugSuggestions([]);
      return;
    }
    const slug = normalizeLoginSlug(loginSlug);
    if (!slug) {
      setSlugStatus("invalid");
      setSlugSuggestions([]);
      return;
    }
    if (!isValidLoginSlugFormat(slug)) {
      setSlugStatus("invalid");
      setSlugSuggestions([]);
      return;
    }
    const seq = ++slugCheckSeq.current;
    setSlugStatus("checking");
    const timer = window.setTimeout(() => {
      companyLoginApi
        .checkSubdomain(slug)
        .then((res) => {
          if (seq !== slugCheckSeq.current) return;
          // Kill-switch off returns invalid for every well-formed slug.
          if (res.status === "invalid" && isValidLoginSlugFormat(slug)) {
            setSlugFeatureOff(true);
            setSlugStatus(null);
            setSlugSuggestions([]);
            return;
          }
          setSlugStatus(res.status);
          setSlugSuggestions(res.suggestions || []);
        })
        .catch((e) => {
          logApiError("SignUp.checkSubdomain", e);
          if (seq !== slugCheckSeq.current) return;
          setSlugStatus(null);
          setSlugSuggestions([]);
        });
    }, 400);
    return () => window.clearTimeout(timer);
  }, [loginSlug, companyName, slugFeatureOff]);

  const [loading, setLoading] = useState(false);
  const [successData, setSuccessData] = useState<{
    companyCode: string;
    pendingActivation: boolean;
  } | null>(null);
  const navigate = useNavigate();

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    setError("");
    if (!companyName.trim() || !email.trim() || !password) {
      setError(t("signup.errRequired"));
      return;
    }
    if (!phone.trim() || phone.trim().length < 5) {
      setError(t("signup.errPhone"));
      return;
    }
    if (packBlocked) {
      setError(pack?.message || t("signup.packBlocked"));
      return;
    }
    if (!acceptedLegalTerms) {
      setError(t("signup.errLegal"));
      return;
    }
    if (dpaAcceptOnline && !acceptDpa) {
      setError(t("signup.errDpa"));
      return;
    }
    if (showSlugUi && slugStatus !== "available") {
      setError("Choose an available company login address before registering.");
      return;
    }
    setLoading(true);
    try {
      const slug = showSlugUi ? normalizeLoginSlug(loginSlug) : undefined;
      const tenant = await api.createTenant({
        name: companyName.trim(),
        tenant_type: businessType,
        phone: phone.trim() || undefined,
        address: address.trim() || undefined,
        country_code: country || undefined,
        legal_country_code: country || undefined,
        ...(slug ? { login_subdomain: slug } : {}),
      });
      await api.register({
        tenant_id: tenant.id,
        email: email.trim(),
        password,
        first_name: firstName.trim() || undefined,
        last_name: lastName.trim() || undefined,
        bootstrap_key: tenant.bootstrap_token ?? undefined,
        accepted_legal_terms: acceptedLegalTerms,
        legal_acceptance_version: CURRENT_LEGAL_ACCEPTANCE_VERSION,
        accepted_ai_disclaimer: acceptAi,
        accepted_dpa: dpaAcceptOnline ? acceptDpa : false,
        legal_pack_region: pack?.pack_region || undefined,
        legal_pack_version: pack?.pack_version || undefined,
      });

      const pending =
        tenant.is_active === false || tenant.activation_status === "pending_activation";

      if (pending) {
        // Founder bootstrap is done; login stays blocked until Super Admin activates.
        setSuccessData({
          companyCode: tenant.company_code ?? String(tenant.id),
          pendingActivation: true,
        });
        return;
      }

      const res = await api.login({
        tenant_id: tenant.id,
        email: email.trim(),
        password,
        login_as: "admin",
      });
      if (applyHandoffIfPresent(res)) return;
      setAuth(res.access_token, res.tenant_id ?? tenant.id);
      setSuccessData({
        companyCode: tenant.company_code ?? String(tenant.id),
        pendingActivation: false,
      });
    } catch (err) {
      setError(err instanceof Error ? err.message : "Registration failed");
    } finally {
      setLoading(false);
    }
  }

  const copyCompanyCode = () => {
    if (successData?.companyCode) {
      navigator.clipboard.writeText(successData.companyCode);
    }
  };

  const goToApp = () => navigate("/app", { replace: true });

  if (successData) {
    const pending = successData.pendingActivation;
    return (
      <div className="min-h-screen flex">
        <div className="hidden lg:flex lg:w-[55%] relative flex-col items-center justify-center p-12 overflow-hidden">
          <picture>
            <source srcSet="/images/auth-bg-register.webp" type="image/webp" />
            <img src="/images/auth-bg-register.png" alt="" className="absolute inset-0 w-full h-full object-cover" />
          </picture>
          <div className="absolute inset-0 bg-gradient-to-br from-gray-900/80 via-gray-900/60 to-primary/25" />
          <div className="absolute top-1/4 -left-20 w-64 h-64 bg-primary/20 rounded-full blur-3xl" />
          <div className="absolute bottom-1/4 -right-20 w-80 h-80 bg-primary/10 rounded-full blur-3xl" />
          <div className="relative z-10 text-center max-w-md">
            <img src="/images/logo-white.svg" alt="Prime7 ERP" className="mx-auto h-28 xl:h-32 w-auto mb-8 drop-shadow-2xl" role="img" />
            <h2 className="text-3xl font-bold text-white mb-4">
              {pending ? "Almost there" : "Welcome to Prime7 ERP"}
            </h2>
            <p className="text-white/80 text-lg mb-10">
              {pending
                ? "Your factory registration is saved. Our team will confirm activation shortly."
                : "Complete garment manufacturing solution for modern businesses"}
            </p>
            <div className="grid grid-cols-2 gap-4 text-left">
              {[
                { icon: Factory, label: "Production" },
                { icon: BarChart3, label: "Finance" },
                { icon: Shield, label: "Merchandising" },
                { icon: Cpu, label: "AI Insights" },
              ].map(({ icon: Icon, label }) => (
                <div key={label} className="flex items-center gap-3 text-white/80">
                  <div className="w-8 h-8 rounded-lg bg-white/15 flex items-center justify-center"><Icon className="h-4 w-4" /></div>
                  <span className="text-sm">{label}</span>
                </div>
              ))}
            </div>
          </div>
        </div>
        <div className="flex-1 flex items-center justify-center relative p-6 bg-gradient-to-b from-surface-subtle to-surface-raised min-h-[60vh]">
          <div className="absolute inset-0 bg-[radial-gradient(ellipse_70%_60%_at_70%_20%,rgba(249,115,22,0.06),transparent)] pointer-events-none" aria-hidden="true" />
          <div className="w-full max-w-md space-y-6 relative z-10">
            <div className="text-center mb-6">
              <img src="/images/logo.png" alt="Prime7 ERP" className="mx-auto h-14 w-auto max-w-full object-contain mb-2" />
            </div>
            <div className="bg-white rounded-xl shadow-lg border border-border-subtle p-8">
              <div className="text-center mb-6">
                <div
                  className={`mx-auto w-12 h-12 rounded-full flex items-center justify-center mb-3 ${
                    pending ? "bg-status-warning-subtle" : "bg-status-success-subtle"
                  }`}
                >
                  {pending ? (
                    <Clock className="h-6 w-6 text-status-warning-foreground" />
                  ) : (
                    <CheckCircle className="h-6 w-6 text-status-success-foreground" />
                  )}
                </div>
                <h2 className="text-xl font-semibold text-text-primary">
                  {pending ? "Registered — waiting for confirmation" : "Registration Successful!"}
                </h2>
                <p className="text-sm text-text-muted mt-1">
                  {pending
                    ? "We will email or call you when the account is ready to sign in."
                    : "Your company has been registered"}
                </p>
              </div>
              <div className="bg-primary/5 border border-primary/20 rounded-lg p-4 text-center mb-4">
                <p className="text-sm text-text-secondary mb-2">Your Company Code</p>
                <div className="flex items-center justify-center gap-2">
                  <span className="text-2xl font-bold font-mono text-primary tracking-wider">{successData.companyCode}</span>
                  <button type="button" onClick={copyCompanyCode} className="p-1 rounded hover:bg-surface-subtle">
                    <Copy className="h-4 w-4 text-text-muted" />
                  </button>
                </div>
                <p className="text-xs text-text-muted mt-2">Save this code — you&apos;ll need it to log in</p>
              </div>
              <p className="text-xs text-text-secondary text-center mb-4">
                {pending
                  ? `Founder account for ${email} is saved. Sign-in opens after activation.`
                  : `When outbound email (SMTP) is configured on the server, a confirmation message is sent to ${email} with your company code and a sign-in link.`}
              </p>
              {pending ? (
                <Link
                  to="/login"
                  className="block w-full py-3 rounded-lg border border-border text-center font-medium text-text-primary hover:bg-surface-subtle"
                >
                  Go to Sign in
                </Link>
              ) : (
                <button
                  type="button"
                  onClick={goToApp}
                  className="w-full py-3 rounded-lg bg-primary hover:bg-primary/90 text-white font-medium"
                >
                  Go to App
                </button>
              )}
            </div>
            <div className="text-center">
              <Link to="/" className="text-sm text-text-muted hover:text-primary transition-colors inline-flex items-center gap-1.5">
                <ArrowLeft className="h-3.5 w-3.5" />
                Back to Website
              </Link>
            </div>
          </div>
        </div>
      </div>
    );
  }

  return (
    <div className="min-h-screen flex">
      <div className="hidden lg:flex lg:w-[55%] relative flex-col items-center justify-center p-12 overflow-hidden">
        <picture>
          <source srcSet="/images/auth-bg-register.webp" type="image/webp" />
          <img src="/images/auth-bg-register.png" alt="" className="absolute inset-0 w-full h-full object-cover" />
        </picture>
        <div className="absolute inset-0 bg-gradient-to-br from-gray-900/80 via-gray-900/60 to-primary/25" />
        <div className="absolute top-1/4 -left-20 w-64 h-64 bg-primary/20 rounded-full blur-3xl" />
        <div className="absolute bottom-1/4 -right-20 w-80 h-80 bg-primary/10 rounded-full blur-3xl" />
        <div className="relative z-10 text-center max-w-md">
          <img src="/images/logo-white.svg" alt="Prime7 ERP" className="mx-auto h-28 xl:h-32 w-auto mb-8 drop-shadow-2xl" role="img" />
          <h1 className="text-3xl font-bold text-white mb-4">Start Your Journey</h1>
          <p className="text-white/80 text-lg mb-10">Register your company and unlock the full power of garment manufacturing ERP</p>
          <div className="grid grid-cols-2 gap-4 text-left">
            {[
              { icon: Factory, label: "Production" },
              { icon: BarChart3, label: "Finance" },
              { icon: Shield, label: "Merchandising" },
              { icon: Cpu, label: "AI Insights" },
            ].map(({ icon: Icon, label }) => (
              <div key={label} className="flex items-center gap-3 text-white/80">
                <div className="w-8 h-8 rounded-lg bg-white/15 flex items-center justify-center"><Icon className="h-4 w-4" /></div>
                <span className="text-sm">{label}</span>
              </div>
            ))}
          </div>
          <div className="flex justify-center gap-8 mt-10">
            <div className="text-center">
              <div className="text-2xl font-bold text-white">500+</div>
              <div className="text-xs text-white/60">Styles Managed</div>
            </div>
            <div className="text-center">
              <div className="text-2xl font-bold text-white">99.9%</div>
              <div className="text-xs text-white/60">Uptime</div>
            </div>
            <div className="text-center">
              <div className="text-2xl font-bold text-white">24/7</div>
              <div className="text-xs text-white/60">Support</div>
            </div>
          </div>
        </div>
      </div>

      <div className="flex-1 flex items-center justify-center relative p-4 lg:p-6 overflow-y-auto bg-gradient-to-b from-surface-subtle to-surface-raised min-h-[60vh]">
        <div className="absolute inset-0 bg-[radial-gradient(ellipse_70%_60%_at_70%_20%,rgba(249,115,22,0.05),transparent)] pointer-events-none" aria-hidden="true" />
        <div className="w-full max-w-lg space-y-4 py-6 relative z-10">
          <div className="text-center mb-4">
            <img src="/images/logo.png" alt="Prime7 ERP" className="mx-auto h-12 w-auto max-w-full object-contain mb-2" />
            <p className="text-text-muted text-xs">Garment Manufacturing ERP</p>
          </div>

          <div className="bg-white rounded-xl shadow-lg border border-border-subtle p-6 lg:p-8">
            <div className="mb-6">
              <div className="flex items-start justify-between gap-2">
                <h2 className="text-xl font-semibold text-text-primary">{t("signup.title")}</h2>
                <LanguageSwitcher />
              </div>
              <p className="text-sm text-text-muted mt-1">{t("signup.subtitle")}</p>
              <p className="text-xs text-text-muted mt-1">{t("signup.mandatoryNote")}</p>
              {planFromQuery === "p7_free" && (
                <p className="mt-2 rounded-lg border border-primary/20 bg-primary/5 px-3 py-2 text-xs text-text-secondary">
                  Starting on the <span className="font-medium text-primary">Free</span> buying-house plan (up to 3 seats).
                </p>
              )}
              {(businessType === "manufacturer" || businessType === "both") && (
                <p className="mt-2 rounded-lg border border-border px-3 py-2 text-xs text-text-secondary">
                  Factory accounts are reviewed before first sign-in.
                </p>
              )}
              <p className="mt-2 text-xs text-text-muted">
                Already have a Prime7 company?{" "}
                <Link
                  to={`/login?next=${encodeURIComponent(`/app/settings/pricing${planFromQuery ? `?upgrade=${planFromQuery}` : ""}`)}`}
                  className="text-primary hover:underline"
                >
                  Sign in to upgrade
                </Link>
              </p>
            </div>

            {error && (
              <div className="mb-4 rounded-lg border border-status-danger/20 bg-status-danger-subtle px-4 py-3 text-sm text-status-danger-foreground">{error}</div>
            )}

            <form onSubmit={handleSubmit} className="space-y-5">
              <div>
                <h3 className="text-sm font-medium text-text-secondary mb-3 flex items-center gap-2">
                  <User className="h-4 w-4 text-primary" />
                  {t("signup.accountInfo")}
                </h3>
                <div className="space-y-3">
                  <div>
                    <label htmlFor="companyName" className="block text-sm font-medium text-text-secondary">{t("signup.companyName")}</label>
                    <div className="relative mt-1">
                      <Building2 className="absolute left-3 top-3 h-4 w-4 text-text-muted" />
                      <input
                        id="companyName"
                        type="text"
                        placeholder="Your Company Ltd."
                        className="w-full pl-10 pr-4 py-2.5 rounded-md border border-border bg-white focus:border-primary focus:ring-2 focus:ring-primary/20 outline-none"
                        value={companyName}
                        onChange={(e) => setCompanyName(e.target.value)}
                        required
                      />
                    </div>
                  </div>
                  {showSlugUi ? (
                    <div>
                      <label htmlFor="loginSlug" className="block text-sm font-medium text-text-secondary">
                        Company login address
                      </label>
                      <div className="mt-1 flex items-stretch rounded-md border border-border bg-white focus-within:border-primary focus-within:ring-2 focus-within:ring-primary/20">
                        <input
                          id="loginSlug"
                          type="text"
                          autoComplete="off"
                          spellCheck={false}
                          className="min-w-0 flex-1 rounded-l-md px-3 py-2.5 font-mono text-sm lowercase outline-none"
                          value={loginSlug}
                          onChange={(e) => {
                            setSlugTouched(true);
                            setLoginSlug(normalizeLoginSlug(e.target.value));
                          }}
                          aria-describedby="loginSlugHelp"
                        />
                        <span className="inline-flex items-center border-l border-border px-3 text-xs text-text-muted whitespace-nowrap">
                          .{loginBaseDomain}
                        </span>
                      </div>
                      <p id="loginSlugHelp" className="mt-1 text-xs text-text-muted">
                        {slugStatus === "checking" && "Checking availability…"}
                        {slugStatus === "available" && (
                          <span className="text-green-700">Available — your team will sign in at this address.</span>
                        )}
                        {slugStatus === "taken" && <span className="text-status-danger-foreground">Already taken.</span>}
                        {slugStatus === "reserved" && (
                          <span className="text-status-danger-foreground">Not allowed. Choose a different address.</span>
                        )}
                        {slugStatus === "invalid" && (
                          <span className="text-status-danger-foreground">Use 3–40 letters, numbers, or hyphens.</span>
                        )}
                        {!slugStatus && "Pick a short address for your company login URL."}
                      </p>
                      {slugSuggestions.length > 0 && slugStatus !== "available" ? (
                        <div className="mt-2 flex flex-wrap gap-2">
                          {slugSuggestions.map((s) => (
                            <button
                              key={s}
                              type="button"
                              className="rounded-md border border-border px-2 py-1 text-xs text-text-secondary hover:bg-surface-subtle"
                              onClick={() => {
                                setSlugTouched(true);
                                setLoginSlug(s);
                              }}
                            >
                              {s}
                            </button>
                          ))}
                        </div>
                      ) : null}
                    </div>
                  ) : null}
                  <div className="grid grid-cols-2 gap-3">
                    <div>
                      <label htmlFor="firstName" className="block text-sm font-medium text-text-secondary">First Name</label>
                      <input
                        id="firstName"
                        type="text"
                        placeholder="John"
                        className="mt-1 w-full px-4 py-2.5 rounded-md border border-border bg-white focus:border-primary focus:ring-2 focus:ring-primary/20 outline-none"
                        value={firstName}
                        onChange={(e) => setFirstName(e.target.value)}
                      />
                    </div>
                    <div>
                      <label htmlFor="lastName" className="block text-sm font-medium text-text-secondary">Last Name</label>
                      <input
                        id="lastName"
                        type="text"
                        placeholder="Doe"
                        className="mt-1 w-full px-4 py-2.5 rounded-md border border-border bg-white focus:border-primary focus:ring-2 focus:ring-primary/20 outline-none"
                        value={lastName}
                        onChange={(e) => setLastName(e.target.value)}
                      />
                    </div>
                  </div>
                  <div>
                    <label htmlFor="email" className="block text-sm font-medium text-text-secondary">{t("signup.email")}</label>
                    <div className="relative mt-1">
                      <Mail className="absolute left-3 top-3 h-4 w-4 text-text-muted" />
                      <input
                        id="email"
                        type="email"
                        placeholder="john@company.com"
                        className="w-full pl-10 pr-4 py-2.5 rounded-md border border-border bg-white focus:border-primary focus:ring-2 focus:ring-primary/20 outline-none"
                        value={email}
                        onChange={(e) => setEmail(e.target.value)}
                        required
                      />
                    </div>
                  </div>
                  <div>
                    <label htmlFor="password" className="block text-sm font-medium text-text-secondary">{t("signup.password")}</label>
                    <PasswordFieldInput
                      id="password"
                      value={password}
                      onChange={setPassword}
                      autoComplete="new-password"
                      placeholder="Min 8 characters"
                      required
                      minLength={8}
                      wrapperClassName="mt-1"
                      inputClassName="w-full py-2.5 rounded-md border border-border bg-white focus:border-primary focus:ring-2 focus:ring-primary/20 outline-none"
                    />
                  </div>
                </div>
              </div>

              <div className="border-t border-border-subtle pt-4">
                <h3 className="text-sm font-medium text-text-secondary mb-3 flex items-center gap-2">
                  <Building2 className="h-4 w-4 text-primary" />
                  {t("signup.companyDetails")}
                </h3>
                <div className="space-y-3">
                  <div>
                    <label htmlFor="phone" className="block text-sm font-medium text-text-secondary">{t("signup.phone")}</label>
                    <div className="relative mt-1">
                      <Phone className="absolute left-3 top-3 h-4 w-4 text-text-muted" />
                      <input
                        id="phone"
                        type="tel"
                        placeholder={phonePlaceholder(country)}
                        className="w-full pl-10 pr-4 py-2.5 rounded-md border border-border bg-white focus:border-primary focus:ring-2 focus:ring-primary/20 outline-none"
                        value={phone}
                        onChange={(e) => setPhone(e.target.value)}
                      />
                    </div>
                    <p className="mt-1 text-[11px] text-text-muted">{t("signup.phoneHelp")}</p>
                  </div>
                  <div>
                    <label htmlFor="address" className="block text-sm font-medium text-text-secondary">{t("signup.address")}</label>
                    <input
                      id="address"
                      type="text"
                      placeholder="Company address"
                      className="mt-1 w-full px-4 py-2.5 rounded-md border border-border bg-white focus:border-primary focus:ring-2 focus:ring-primary/20 outline-none"
                      value={address}
                      onChange={(e) => setAddress(e.target.value)}
                    />
                  </div>
                  <div className="grid grid-cols-2 gap-3">
                    <div>
                      <label htmlFor="country" className="block text-sm font-medium text-text-secondary">{t("signup.legalCountry")}</label>
                      <select
                        id="country"
                        className="mt-1 w-full px-4 py-2.5 rounded-md border border-border bg-white focus:border-primary focus:ring-2 focus:ring-primary/20 outline-none"
                        value={country}
                        onChange={(e) => setCountry(e.target.value)}
                      >
                        <option value="">Select country</option>
                        <option value="BD">Bangladesh</option>
                        <option value="IN">India</option>
                        <option value="CN">China</option>
                        <option value="VN">Vietnam</option>
                        <option value="PK">Pakistan</option>
                        <option value="LK">Sri Lanka</option>
                        <option value="MM">Myanmar</option>
                        <option value="KH">Cambodia</option>
                        <option value="TR">Turkey</option>
                        <option value="US">United States</option>
                        <option value="GB">United Kingdom</option>
                        <option value="DE">Germany</option>
                        <option value="OTHER">Other</option>
                      </select>
                      <p className="mt-1 text-[11px] text-text-muted">{t("signup.legalCountryHelp")}</p>
                    </div>
                    <div>
                      <label htmlFor="businessType" className="block text-sm font-medium text-text-secondary">{t("signup.businessType")}</label>
                      <select
                        id="businessType"
                        className="mt-1 w-full px-4 py-2.5 rounded-md border border-border bg-white focus:border-primary focus:ring-2 focus:ring-primary/20 outline-none"
                        value={businessType}
                        onChange={(e) => setBusinessType(e.target.value as TenantType)}
                      >
                        <option value="manufacturer">Manufacturer</option>
                        <option value="buying_house">Buying House</option>
                        <option value="both">Both</option>
                      </select>
                    </div>
                  </div>
                </div>
              </div>

              <div className="rounded-xl border border-border bg-surface-subtle/80 p-4 space-y-3">
                <div className="flex items-start gap-3">
                  <div className="mt-0.5 flex h-9 w-9 shrink-0 items-center justify-center rounded-lg bg-primary/10 text-primary">
                    <FileCheck className="h-4 w-4" />
                  </div>
                  <div>
                    <p className="text-sm font-semibold text-text-primary">{t("signup.legalTitle")}</p>
                    <p className="text-xs text-text-muted mt-1 leading-relaxed">
                      {t("signup.legalIntro")}
                    </p>
                  </div>
                </div>

                <div className="flex flex-wrap gap-2">
                  {legalDocumentLinks.map((doc) => (
                    <Link
                      key={doc.to}
                      to={doc.to}
                      className="inline-flex items-center rounded-full border border-border bg-white px-3 py-1 text-xs font-medium text-text-secondary hover:border-primary/30 hover:text-primary transition-colors"
                    >
                      {doc.label}
                    </Link>
                  ))}
                </div>

                {packState === "loading" && <p className="text-xs text-text-muted">{t("signup.packLoading")}</p>}
                {packState === "error" && <p className="text-xs text-text-muted">{t("signup.packUnavailable")}</p>}
                {pack && (
                  <p className="text-xs font-medium text-text-secondary">
                    {t("signup.packRegion", { region: pack.pack_region, version: pack.pack_version })}
                  </p>
                )}
                {packBlocked && (
                  <div
                    role="alert"
                    className="rounded-lg border border-status-danger/20 bg-status-danger-subtle px-3 py-2 text-xs text-status-danger-foreground"
                  >
                    {pack?.message || t("signup.packBlocked")}
                  </div>
                )}

                {[
                  { id: "acceptTerms", checked: acceptTerms, set: setAcceptTerms, label: t("signup.acceptTerms") },
                  { id: "acceptPrivacy", checked: acceptPrivacy, set: setAcceptPrivacy, label: t("signup.acceptPrivacy") },
                  { id: "acceptAi", checked: acceptAi, set: setAcceptAi, label: t("signup.acceptAi") },
                ].map((row) => (
                  <label
                    key={row.id}
                    htmlFor={row.id}
                    className="flex items-start gap-3 rounded-lg border border-border bg-white px-4 py-3"
                  >
                    <input
                      id={row.id}
                      type="checkbox"
                      className="mt-0.5 h-4 w-4 rounded border-border text-primary focus:ring-2 focus:ring-primary/20"
                      checked={row.checked}
                      onChange={(e) => row.set(e.target.checked)}
                      required
                    />
                    <span className="text-xs text-text-muted leading-relaxed">{row.label}</span>
                  </label>
                ))}

                {dpaAcceptOnline ? (
                  <label
                    htmlFor="acceptDpa"
                    className="flex items-start gap-3 rounded-lg border border-border bg-white px-4 py-3"
                  >
                    <input
                      id="acceptDpa"
                      type="checkbox"
                      className="mt-0.5 h-4 w-4 rounded border-border text-primary focus:ring-2 focus:ring-primary/20"
                      checked={acceptDpa}
                      onChange={(e) => setAcceptDpa(e.target.checked)}
                      required
                    />
                    <span className="text-xs text-text-muted leading-relaxed">{t("signup.acceptDpa")}</span>
                  </label>
                ) : (
                  <p className="text-xs text-text-muted">
                    {t("signup.dpaLinkOnly")}{" "}
                    <Link to="/legal/dpa" className="text-primary hover:underline">
                      {t("signup.dpaDownload")}
                    </Link>
                  </p>
                )}

                <p className="text-[11px] text-text-muted">
                  Acceptance version: <span className="font-mono">{CURRENT_LEGAL_ACCEPTANCE_VERSION}</span>
                </p>
              </div>

              <button
                type="submit"
                disabled={
                  loading ||
                  !acceptedLegalTerms ||
                  packBlocked ||
                  (dpaAcceptOnline && !acceptDpa) ||
                  !slugOk ||
                  slugStatus === "checking"
                }
                className="w-full py-3 rounded-md bg-primary hover:bg-primary/90 text-white font-medium disabled:opacity-60 disabled:cursor-not-allowed transition-colors mt-2"
              >
                {loading ? t("signup.creating") : t("signup.register")}
              </button>
            </form>

            <div className="text-center text-sm text-text-muted mt-4">
              {t("signup.haveAccount")}{" "}
              <Link to="/login" className="text-primary hover:text-primary/80 font-medium">
                {t("signup.signIn")}
              </Link>
            </div>
          </div>

          <div className="text-center">
            <Link to="/" className="text-sm text-text-muted hover:text-primary transition-colors inline-flex items-center gap-1.5">
              <ArrowLeft className="h-3.5 w-3.5" />
              Back to Website
            </Link>
          </div>
        </div>
      </div>
    </div>
  );
}
