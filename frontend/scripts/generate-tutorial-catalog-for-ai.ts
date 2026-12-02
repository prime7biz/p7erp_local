/**
 * Writes a slim tutorial catalog JSON for the backend AI agent (`search_tutorials`).
 * Fields: id, title, summary, keywords, routes — no article bodies or media.
 *
 * Run: npm run generate:ai-tutorial-catalog
 * (also chained from generate:help-index / prebuild)
 */
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { tutorialSections } from "../src/data/tutorials/tutorialSections.ts";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const OUT_FILE = path.join(
  __dirname,
  "..",
  "..",
  "backend",
  "app",
  "modules",
  "ai_tool",
  "data",
  "tutorial_catalog.generated.json",
);

type CatalogEntry = {
  id: string;
  title: string;
  summary?: string;
  keywords: string[];
  routes: string[];
};

export function buildCatalog(): CatalogEntry[] {
  const entries: CatalogEntry[] = [];
  for (const section of tutorialSections) {
    for (const article of section.articles) {
      entries.push({
        id: article.id,
        title: article.title,
        ...(article.summary ? { summary: article.summary } : {}),
        keywords: [...(article.keywords || []), ...(article.tags || [])],
        routes: [...(article.relatedAppRoutes || [])],
      });
    }
  }
  return entries;
}

const isMain = process.argv[1] && path.resolve(process.argv[1]) === fileURLToPath(import.meta.url);
if (isMain) {
  fs.mkdirSync(path.dirname(OUT_FILE), { recursive: true });
  const catalog = buildCatalog();
  fs.writeFileSync(OUT_FILE, `${JSON.stringify(catalog, null, 2)}\n`, "utf8");
  console.log(`Wrote ${path.relative(process.cwd(), OUT_FILE)} (${catalog.length} articles)`);
}
