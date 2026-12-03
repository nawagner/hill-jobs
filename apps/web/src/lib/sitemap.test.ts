import { buildSitemap } from "./sitemap";

describe("buildSitemap", () => {
  it("lists the static pages and each open job on the canonical host", () => {
    const xml = buildSitemap([
      { slug: "senate-101", updated_at: "2026-12-01T15:30:00+00:00" },
      { slug: "loc-201", updated_at: null },
    ]);
    expect(xml).toContain("<loc>https://hill-jobs.org/</loc>");
    expect(xml).toContain("<loc>https://hill-jobs.org/subscribe</loc>");
    expect(xml).toContain("<loc>https://hill-jobs.org/jobs/senate-101</loc>");
    expect(xml).toContain("<lastmod>2026-12-01</lastmod>");
    expect(xml).toContain("<loc>https://hill-jobs.org/jobs/loc-201</loc>");
    expect(xml.startsWith('<?xml version="1.0" encoding="UTF-8"?>')).toBe(true);
  });

  it("escapes slugs so the XML stays valid", () => {
    const xml = buildSitemap([{ slug: "a&b", updated_at: "not a date" }]);
    expect(xml).toContain("<loc>https://hill-jobs.org/jobs/a%26b</loc>");
    expect(xml).not.toContain("<lastmod>");
  });
});
