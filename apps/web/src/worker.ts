import { buildSitemap, type SitemapJob } from "./lib/sitemap";

export interface Env {
  API_BASE_URL: string;
  ASSETS: { fetch(request: Request): Promise<Response> };
}

export default {
  async fetch(request: Request, env: Env): Promise<Response> {
    const url = new URL(request.url);

    if (url.pathname === "/sitemap.xml") {
      return sitemapResponse(env);
    }

    if (url.pathname.startsWith("/api/")) {
      const upstream = new URL(url.pathname + url.search, env.API_BASE_URL);
      const headers: Record<string, string> = { "Accept": "application/json" };
      const contentType = request.headers.get("Content-Type");
      if (contentType) {
        headers["Content-Type"] = contentType;
      }
      const response = await fetch(upstream.toString(), {
        method: request.method,
        headers,
        body: request.method !== "GET" && request.method !== "HEAD" ? request.body : undefined,
      });
      const responseHeaders: Record<string, string> = {
        "Content-Type": response.headers.get("Content-Type") || "application/json",
      };
      if (request.method === "GET") {
        responseHeaders["Cache-Control"] = "public, max-age=60";
      }
      return new Response(response.body, {
        status: response.status,
        headers: responseHeaders,
      });
    }

    return env.ASSETS.fetch(request);
  },
};

async function sitemapResponse(env: Env): Promise<Response> {
  let jobs: SitemapJob[] = [];
  try {
    const upstream = await fetch(new URL("/api/sitemap-jobs", env.API_BASE_URL).toString(), {
      headers: { Accept: "application/json" },
    });
    if (upstream.ok) {
      jobs = (await upstream.json()) as SitemapJob[];
    }
  } catch {
    // Serve the static pages alone rather than failing the whole sitemap.
  }
  return new Response(buildSitemap(jobs), {
    headers: {
      "Content-Type": "application/xml; charset=utf-8",
      // Short cache when the job list didn't load, so the next crawl retries.
      "Cache-Control": jobs.length ? "public, max-age=3600" : "public, max-age=300",
    },
  });
}
