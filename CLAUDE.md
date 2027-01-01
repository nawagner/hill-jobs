# Hill Jobs Project Notes

## Railway CLI

Project: `hill-jobs`, Environment: `production`

### Services
- **beneficial-beauty** — FastAPI backend (API service)
  - Domain: `https://beneficial-beauty-production.up.railway.app`
- **Postgres** — Database
- **ingest-cron** — Daily ingestion of all sources (`apps/api/scripts/cron_ingest.py`)
  - Built from the same `apps/api/Dockerfile` as the API; the service variable `INSTALL_CHROMIUM=1` adds Chromium for CSOD
  - Settings (Railway dashboard): root dir `/apps/api`, start command `uv run --no-sync python scripts/cron_ingest.py`, cron `0 10 * * *` (UTC), restart policy `NEVER`
  - The repo-root `railway.toml` overrides dashboard build settings for every service, so don't point a service at a different Dockerfile from the dashboard
  - Variables reference `beneficial-beauty` (`DATABASE_URL`, `USAJOBS_API_KEY`, `OPENROUTER_API_KEY`); HVAPS also needs `GMAIL_APP_PASSWORD` (and `GMAIL_ADDRESS` if not the default)
  - Sources that error or unexpectedly return 0 jobs are retried up to three times, waiting 5, 15 and 25 minutes before each retry pass; it exits non-zero only if they still fail after the last try, so check its deployment status/logs when data looks stale. A source whose site is down (5xx, 429, timeout) is only a warning in the logs until it has gone 60 hours without a successful sync (`OUTAGE_GRACE`)
- **newsletter-cron** — Weekly "Subscribe to Job Alerts" digest (`apps/api/scripts/send_newsletter.py`)
  - Same Dockerfile (no Chromium); start command `uv run --no-sync python scripts/send_newsletter.py`, cron `30 11 * * 1` (Mondays 11:30 UTC, after the 10:00 ingest), restart policy `NEVER`
  - Variables reference `beneficial-beauty` (`DATABASE_URL`, `RESEND_API_KEY`); sends from `alerts@newsletters.hill-jobs.org` via Resend
  - Only emails confirmed subscribers with matching jobs first seen or posted in the last 7 days (or every open job posted in the last 30 days, if they picked "Last 30 days"), at most once per 6 days; `--dry-run` logs what it would send
  - Don't try `--test-to EMAIL` by editing this service's start command and schedule: in October 2026 the new schedule took effect but the edited command didn't, and it sent the real weekly digest to every subscriber

### Useful commands
```bash
railway status                          # Show linked project/env
railway service status --all            # List all services and their status
railway domain --service beneficial-beauty  # Show/manage domains for the API
railway logs --service beneficial-beauty    # View API logs
railway variable --service beneficial-beauty  # Manage env vars
```

### Direct database access

For ad-hoc queries, connect directly instead of going through the Railway CLI:
```bash
# From apps/api/, using psycopg (no psycopg2):
# Get the DATABASE_URL from Railway (never hardcode credentials):
DATABASE_URL=$(railway variables --service Postgres --json 2>&1 | python3 -c "import sys,json; print(json.load(sys.stdin)['DATABASE_URL'])") \
  uv run python -c "
from sqlalchemy import create_engine, text
import os
engine = create_engine(os.environ['DATABASE_URL'])
with engine.connect() as conn:
    for r in conn.execute(text('SELECT id, title FROM jobs LIMIT 5')).fetchall():
        print(r)
"
```

### Notes
- `railway service` requires a service name in non-interactive mode
- Use `--service <name>` flag or `--all` when no service is linked
- `railway domain` without args on an unlinked service errors; pass `--service`

## Monorepo Structure

- `apps/api/` — Python FastAPI backend (deployed to Railway)
- `apps/web/` — Frontend (to be deployed to Cloudflare Workers)
- `apps/email-worker/` — Cloudflare email worker for House bulletin parsing

## Browser Scraping

For JavaScript-rendered career sites (e.g., CSOD/csodfed.com), use the `agent-browser` CLI tool instead of Playwright. It's installed globally via npm and provides headless browser automation via simple CLI commands (`open`, `wait`, `eval`, `close`).

## API Endpoints

Public:
- `GET /api/jobs?q=&role_kind=&organization=&member=&party=&state=&committee=&status=&posted_since_days=&page=`
  - `organization` is a top-level organization ("U.S. Senate", "Library of Congress"; see `TOP_ORGANIZATIONS` in `apps/api/app/data/organizations.py`). Members and committees have their own filters; `committee` matches the committee's own staff and its members' offices
  - Keyword search is in `apps/api/app/search/keywords.py`. If `q` matches nothing but looks misspelled, the results are for `corrected_query` instead
- `GET /api/jobs/{slug}`
- `GET /api/jobs/{slug}/similar` — up to 4 similar open jobs, shown on a closed job's page
- `GET /api/organizations` — top-level organizations with open jobs
- `GET /api/members` — members of Congress with open jobs (canonical name, chamber, party, state)
- `GET /api/role-kinds`

Protected (requires `x-internal-token` header):
- `POST /api/internal/ingest/run`
- `POST /api/internal/ingest/hvaps?pdf_url=<url>` — HVAPS PDF bulletin ingest (manual fallback; HVAPS is normally picked up automatically from Gmail)

## Triggering Ingestion

Ingestion runs daily on the `ingest-cron` Railway service. Don't move it back to a GitHub Actions `schedule:`: GitHub disables scheduled workflows after 60 days without repo activity, which silently froze the site from August to October 2026.

To trigger the server-side (non-browser) sources manually:
```bash
# Get the token (table output truncates long values, always use --json)
TOKEN=$(railway variables --service beneficial-beauty --json 2>&1 | python3 -c "import sys,json; print(json.load(sys.stdin)['INTERNAL_INGEST_TOKEN'])")
curl -X POST "https://beneficial-beauty-production.up.railway.app/api/internal/ingest/run" -H "x-internal-token: $TOKEN"

# Manual HVAPS fallback (only needed if the email adapter missed a bulletin)
curl -X POST "https://beneficial-beauty-production.up.railway.app/api/internal/ingest/hvaps?pdf_url=<PASTE_PDF_URL_HERE>" -H "x-internal-token: $TOKEN"
```

## Ingestion Sources

| Adapter | Source System | Method | Runs On |
|---|---|---|---|
| `HouseDemsResumebankAdapter` | `house-dems-resumebank` | REST API (domewatch.us) | Railway cron |
| `SenateAdapter` | `senate-webscribble` | REST API | Railway cron |
| `LocAdapter` | `loc-careers` | JSON API (loc.gov `?fo=json`; HTML is behind Cloudflare) | Railway cron |
| `UsajobsAdapter` (AOC) | `aoc-usajobs` | USAJobs API (needs key) | Railway cron |
| `UsajobsAdapter` (GAO) | `gao-usajobs` | USAJobs API (needs key) | Railway cron |
| `UsajobsAdapter` (GPO) | `gpo-usajobs` | USAJobs API (needs key) | Railway cron |
| `CboBizmerlinAdapter` | `cbo-bizmerlin` | REST API (cbo.clayhr.com, formerly BizMerlin) | Railway cron |
| `CsodAdapter` | `csod-house-cao`, `csod-house-clerk`, `csod-house-saa`, `csod-house-green-gold`, `csod-uscp` | Playwright (Chromium) | Railway cron |
| `HvapsEmailAdapter` | `house-hvaps` | Gmail IMAP → PDF parsing (GPT-6.1 Terra via OpenRouter fills in a new listing's title or office only when the parser falls back and the answer comes from the listing's hiring sentence; `llm_hvaps_extractor.py`, measured by `scripts/eval_hvaps_llm.py`) | Railway cron |
| HVAPS endpoint | `house-hvaps` | PDF parsing (manual URL fallback) | Railway API |
| `ManualAdapter` | `manual` | Hand-added entries in `apps/api/app/data/manual_jobs.py` | Railway cron |

To post a job that no source carries (e.g. one an office announced only in a press release), add an entry to `MANUAL_JOBS`; it goes live at the next daily ingest after the merge deploys. Remove the entry, or set `closing_at`, to close it. An HVAPS or Domewatch copy of the same office and title is skipped as a duplicate while the manual entry is open.

## Member Data

`apps/api/app/data/member_data.py` holds the members of Congress that the Member, Party, State and Committee filters match employers against. It is generated from unitedstates/congress-legislators. Rerun the generator when members or committee assignments change:

```bash
cd apps/api && uv run --with pyyaml python scripts/generate_member_data.py
```

Since January 1, 2027 it also holds the members-elect of the 120th Congress, because congress-legislators didn't list them yet, and still holds the members they replace. Once congress-legislators lists the new Congress, a rerun drops those who left. New committee assignments come later in January or February, so rerun it again then.

## Changelog

Update `CHANGELOG.md` at the repo root when making major changes (new adapters, new features, breaking changes, significant bug fixes). Keep entries concise.

## Running Tests

```bash
cd apps/api && uv run pytest tests/ -v
```

`tests/search` runs on SQLite, and on Postgres too if `TEST_POSTGRES_URL` points at an empty scratch database (its tables are created and dropped). In GitHub Actions a missing URL fails them. `tests/ingest/test_live_scrape.py` hits the real job sites and takes 5 to 10 minutes, mostly the Senate's rate-limit pauses. If Playwright's own Chromium isn't installed, set `CSOD_CHROMIUM_PATH` to another Chromium for the CSOD scraper (Claude Code's cloud containers are detected automatically). The HVAPS tests need `GMAIL_APP_PASSWORD` and are skipped without it, except in GitHub Actions, where they fail.
