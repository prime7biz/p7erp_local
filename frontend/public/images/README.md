# Public images

Brand and marketing assets. Used by public layout, app sidebar, landing, login, and signup.

**Brand**
- **logo.png** – Prime7 ERP brand logo. Used in header, app sidebar, and light backgrounds.
- **og-default.png** – Default Open Graph / Twitter social preview image (1200×630). Referenced in `src/components/Seo.tsx`.
- **logo-white.svg** – White logo for dark backgrounds (login, register, footer).

**Backgrounds & patterns**
- **hero-bg.svg** – Legacy hero background (landing, etc.).
- **auth-bg-login.png** – Left-panel background for the login page (atmospheric dark gradient).
- **auth-bg-register.png** – Left-panel background for the register/signup page (distinct dark gradient).
- **logo-prime7-brand.png** – Optional Prime7 ERP branding asset (orange bar with logo text).
- **hero-factory.svg** – Hero background on landing and final CTA.
- **tech-pattern.svg** – Subtle pattern for landing AI section, About, and Buying House CTA.

**Landing**
- **ai-brain.svg** – AI section illustration on landing.
- **prime7-dashboard.png** – Prime7 ERP Dashboard preview (live production snapshot, line efficiency) for the “Your command center” section.
- **prime7-dashboard.webp** – WebP copy of the dashboard (1440×900), used by `<picture>` on the homepage hero.
- **prime7-dashboard-800.webp** – 800px WebP copy of the dashboard for small screens (homepage hero `srcset`; the preload in `src/components/Seo.tsx` uses the same list, see `src/config/heroImage.ts`).

**Features page (topic-relevant module visuals)**
- **finance-analytics.png** / **.webp** – Finance & analytics dashboard illustration.
- **inventory-visual.png** / **.webp** – Inventory / warehouse management illustration.
- **production-visual.png** / **.webp** – Garment production floor illustration.
- **ai-brain-features.png** / **.webp** – AI / neural network visualization for features.

**Buying House page**
- **buying-house-global.png** / **.webp** – Global buying house / supply chain operations illustration.

The `.webp` copies were made from the `.png` files with `sharp-cli` (quality 80, `npx --yes sharp-cli@5 -i <file>.png -o <file>.webp`). Keep the `.png` next to each `.webp`: browsers without WebP use the PNG fallback in `<picture>`.
