/**
 * Homepage hero dashboard image (the largest above-the-fold image, so the LCP element).
 * Used by the <img> in components/public/landing/LandingEnhancements.tsx and by the preload in
 * components/Seo.tsx. Both must use the same values, or the browser downloads the image twice.
 */
export const HERO_IMAGE_WEBP_SRC = "/images/prime7-dashboard.webp";
export const HERO_IMAGE_PNG_SRC = "/images/prime7-dashboard.png";
export const HERO_IMAGE_WEBP_SRCSET = "/images/prime7-dashboard-800.webp 800w, /images/prime7-dashboard.webp 1440w";
export const HERO_IMAGE_SIZES = "(max-width: 1024px) 100vw, 640px";
