/**
 * Build-time entry for pre-rendering public marketing pages.
 *
 * `vite build --ssr src/prerender/entryServer.tsx --outDir dist-ssr` bundles this file for Node;
 * scripts/inject-static-route-html.ts renders the elements below and writes the result into
 * dist/<path>/index.html. It is never loaded in the browser.
 *
 * The same <Seo /> and <AppRouter /> the browser uses are rendered here, so the HTML that
 * search engines and link previews read matches what visitors see after JavaScript loads.
 */
import { Suspense, type ReactElement } from "react";
import { HelmetProvider } from "react-helmet-async";
import { StaticRouter } from "react-router-dom";
import { AppRouter } from "@/app/router";
import { Seo } from "@/components/Seo";
import { AppRoot } from "@/AppRoot";
import { LoginPrerenderSummary } from "@/prerender/LoginPrerenderSummary";
import { FormPagePrerenderSummary } from "@/prerender/FormPagePrerenderSummary";
import { FORM_PAGE_SUMMARIES } from "@/prerender/formPageSummaries";

/** Which lazy public routes the last page rendered (written into the HTML for hydration preloading). */
export { renderedRouteIds, resetRenderedRouteIds } from "@/app/lazyRoute";

/** Head tags only (title, meta, canonical, JSON-LD) for pages whose body is not pre-rendered. */
export function headElement(pathname: string, helmetContext: object): ReactElement {
  return (
    <HelmetProvider context={helmetContext}>
      <StaticRouter location={pathname}>
        <Seo />
      </StaticRouter>
    </HelmetProvider>
  );
}

/**
 * Head tags plus the page body. For /login the body is a static, form-free summary (LoginPrerenderSummary)
 * because the real login page is client-only. Pages with a form (FORM_PAGE_SUMMARIES) get the same kind of
 * static copy so search engines do not see an empty page. Every other page renders exactly as the public
 * route does on first load (swap mode).
 */
export function pageElement(pathname: string, helmetContext: object): ReactElement {
  if (pathname === "/login") {
    return (
      <HelmetProvider context={helmetContext}>
        <StaticRouter location={pathname}>
          <Seo />
          <LoginPrerenderSummary />
        </StaticRouter>
      </HelmetProvider>
    );
  }
  const formSummary = FORM_PAGE_SUMMARIES[pathname];
  if (formSummary) {
    return (
      <HelmetProvider context={helmetContext}>
        <StaticRouter location={pathname}>
          <Seo />
          <FormPagePrerenderSummary summary={formSummary} />
        </StaticRouter>
      </HelmetProvider>
    );
  }
  return (
    <HelmetProvider context={helmetContext}>
      <StaticRouter location={pathname}>
        <Seo />
        <Suspense fallback={null}>
          <AppRouter />
        </Suspense>
      </StaticRouter>
    </HelmetProvider>
  );
}

/** The full browser app tree (src/AppRoot.tsx) for hydration mode (PRERENDER_HYDRATE=true). */
export function hydratableElement(pathname: string, helmetContext: object): ReactElement {
  return (
    <AppRoot
      helmetContext={helmetContext}
      renderRouter={(children) => <StaticRouter location={pathname}>{children}</StaticRouter>}
    />
  );
}
