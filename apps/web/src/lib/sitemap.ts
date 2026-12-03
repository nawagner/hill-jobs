// Builds https://hill-jobs.org/sitemap.xml from the API's list of open jobs.
// The Worker (src/worker.ts) serves it; robots.txt in public/ points here.

export const SITE_URL = "https://hill-jobs.org";

/** Pages that exist whether or not any jobs are open. */
const STATIC_PATHS = ["/", "/subscribe"];

export interface SitemapJob {
  slug: string;
  updated_at: string | null;
}

function escapeXml(value: string): string {
  return value
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&apos;");
}

function urlEntry(loc: string, lastmod?: string | null): string {
  const lines = [`  <url>`, `    <loc>${escapeXml(loc)}</loc>`];
  if (lastmod) {
    const date = new Date(lastmod);
    if (!Number.isNaN(date.getTime())) {
      lines.push(`    <lastmod>${date.toISOString().slice(0, 10)}</lastmod>`);
    }
  }
  lines.push(`  </url>`);
  return lines.join("\n");
}

export function buildSitemap(jobs: SitemapJob[]): string {
  const entries = [
    ...STATIC_PATHS.map((path) => urlEntry(`${SITE_URL}${path}`)),
    ...jobs.map((job) =>
      urlEntry(`${SITE_URL}/jobs/${encodeURIComponent(job.slug)}`, job.updated_at),
    ),
  ];
  return [
    `<?xml version="1.0" encoding="UTF-8"?>`,
    `<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">`,
    ...entries,
    `</urlset>`,
    ``,
  ].join("\n");
}
