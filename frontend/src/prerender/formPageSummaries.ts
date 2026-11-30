import type { FormPageSummary } from "@/prerender/FormPagePrerenderSummary";

/**
 * Static copy for public pages whose body is a form. Used only by the build-time pre-render
 * (src/prerender/entryServer.tsx). Keep it in line with the real page text; do not add claims
 * that the page does not make.
 */
export const FORM_PAGE_SUMMARIES: Readonly<Record<string, FormPageSummary>> = {
  "/contact": {
    title: "Contact Prime7 ERP",
    intro:
      "Whether you are exploring ERP options or ready to get started, our team can help you find the right solution for your garment manufacturing operations.",
    points: [
      "Office hours: Saturday to Thursday, 9:00 AM to 6:00 PM (Bangladesh time, UTC+6). Closed on Friday.",
      "Send us a message with your company name, your role and what you want to manage.",
      "Support and help for existing customers is listed on the support page.",
    ],
    links: [
      { to: "/book-demo", label: "book a live demo" },
      { to: "/signup", label: "start a free trial" },
      { to: "/support", label: "support" },
    ],
  },
  "/book-demo": {
    title: "Book a live demo of Prime7 ERP",
    intro:
      "A product specialist walks you through Prime7 ERP using a sample garment company: your order flow, your documents and your questions.",
    points: [
      "45 minutes over Google Meet, Zoom or at your office in Dhaka.",
      "We show only the modules you tick, from inquiry and costing to LC, stock, payroll and accounts.",
      "We confirm a time with you within one working day (Sunday to Thursday, Bangladesh time).",
    ],
    links: [
      { to: "/signup", label: "start a free trial" },
      { to: "/features", label: "features" },
      { to: "/pricing", label: "pricing" },
    ],
  },
  "/roi-calculator": {
    title: "ERP ROI Calculator for garment factories",
    intro:
      "Enter your own numbers to estimate how much admin time your team could get back. The estimate covers only admin time: re-typing between Excel sheets, chasing order status, reconciling stock and vouchers. It does not count sales growth or penalty savings.",
    points: [
      "Start low. 20 to 30 percent is a cautious figure for teams moving off spreadsheets.",
      "The result is an estimate based on the figures you enter.",
    ],
    links: [
      { to: "/features", label: "features" },
      { to: "/book-demo", label: "book a demo" },
    ],
  },
  "/signup": {
    title: "Start your Prime7 ERP free trial",
    intro: "Register your company to start a free trial of Prime7 ERP for your garment business.",
    points: [
      "Register your company with a company code, then sign in with your username or email and password.",
      "Not ready to sign up? Book a live demo first.",
    ],
    links: [
      { to: "/book-demo", label: "book a live demo" },
      { to: "/pricing", label: "pricing" },
      { to: "/login", label: "log in" },
    ],
  },
};
