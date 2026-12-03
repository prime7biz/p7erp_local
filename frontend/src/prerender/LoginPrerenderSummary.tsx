import { Link } from "react-router-dom";

/**
 * Static, form-free text for /login in the pre-rendered HTML (build time only).
 *
 * Search engines and link previews read this copy before any JavaScript runs. It has no inputs,
 * so nothing a visitor types before the app loads can be lost. The real sign-in form (UnifiedLoginPage)
 * takes over in the browser and replaces this copy when it is ready.
 */
export function LoginPrerenderSummary() {
  return (
    <main className="min-h-screen flex items-center justify-center bg-white px-6 py-12">
      <div className="max-w-xl w-full">
        <img src="/images/logo.png" alt="Prime7 ERP" className="h-12 w-auto max-w-full object-contain mb-6" width={215} height={48} />
        <h1 className="text-3xl font-bold text-gray-900 mb-3">Prime7ERP Login</h1>
        <p className="text-base text-gray-700 mb-6">
          Sign in to Prime7 ERP at prime7erp.com/login with your company code, your username or email, and your
          password.
        </p>

        <h2 className="text-xl font-semibold text-gray-900 mb-2">Who signs in here</h2>
        <ul className="list-disc pl-6 text-gray-700 mb-6 space-y-1">
          <li>Staff and tenant admins, for the full ERP</li>
          <li>Customers, through the customer portal</li>
          <li>Financiers, through the financier portal</li>
          <li>Suppliers, through the supplier portal</li>
        </ul>

        <p className="text-sm text-gray-600 mb-4">Loading the sign-in form...</p>

        <p className="text-sm text-gray-700">
          New to Prime7 ERP? See <Link to="/features">features</Link>, <Link to="/pricing">pricing</Link> or{" "}
          <Link to="/book-demo">book a demo</Link>.
        </p>
      </div>
    </main>
  );
}
