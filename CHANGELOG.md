# Changelog

## 2027-01-01

- New members of Congress: add the 115 representatives and 17 senators who take office on January 3, so the Member, Party and State filters and alerts find their jobs. unitedstates/congress-legislators doesn't list them yet, so `generate_member_data.py` takes them from the House Clerk's members-elect file and a list of senators-elect in the script. "-elect" titles ("Congressman-elect", "Rep.-Elect", "Member-elect") now match members
- Members: add Senators Sherrod Brown and Kevin Hern and Rep. Mark Tedford, sworn in since the last update, and remove Alan Armstrong, Jon Husted, Lauren Boebert and Jimmy Gomez, whom congress-legislators no longer lists
- Keyword search: list jobs with every search word in the title first, then the employer or location, then the description, newest first within each. Sorting by date alone put 34% of matching titles in the first 10 results on a week of real searches; this puts 96%
- Keyword search: "intern" and "internship" now find the same jobs, and no longer jobs that only say "internal" or "international", which Postgres stems to "intern"
- Keyword search: a misspelled search that finds nothing shows results for the nearest spelling (`rapidfuzz`), and says so. `GET /api/jobs` returns it as `corrected_query`
- Job descriptions: remove scripts and other unsafe HTML with `nh3` before serving them, since they come from other sites and the page renders them as is. Pasted-in fonts and styles go too
- CI: run the search tests on Postgres, which production uses, as well as SQLite
- Phones: fit the home page to the screen. The Committee menu was as wide as its longest name and made the page 754px wide on a 390px screen. Filters are now two columns, and the header links to job alerts, which phones had no link to
- Job alerts: link to `/subscribe` from search results, empty searches and job pages, with the current search filled in. Alerts can now have keywords (the API already accepted `q`), which the preferences page shows and keeps
- Closed jobs: say the position is closed, drop "Apply directly", and list up to four similar open jobs from the new `GET /api/jobs/{slug}/similar`
- Search results: sort jobs with no posting date (HVAPS, CSOD) by when they were first seen instead of last, and show that date as "Added". 139 open jobs started on page 19
- Following a link now opens the next page at its top

## 2026-12-26

- `ingest-cron`: a source whose site is down (5xx, 429, timeout or dropped connection) after every retry no longer fails the run if it synced in the last 60 hours; it's logged as a warning and picked up by the next daily run. A third daily miss in a row, or any other error, still exits non-zero. On 2026-12-26 loc.gov answered 503, 520 and 525 for the whole 45-minute retry window and was still failing 20 minutes later, so the run was marked crashed although the other 13 sources had synced
- Live scrape tests: stop failing when the House CAO has no openings. It had none from 2026-12-01 to 12-10, which failed 3 CI runs although the scraper was right. The "has jobs" and "has details" checks moved to Green & Gold, on the same host, which always has openings
- Live scrape tests: run the CSOD ones on machines with a different Chromium build than Playwright pins (new `CSOD_CHROMIUM_PATH` setting, unset in production), and skip the HVAPS ones where there's no `GMAIL_APP_PASSWORD`. In GitHub Actions a missing password still fails them

## 2026-12-14

- LoC: retry Cloudflare's 520-526 errors (no good answer from loc.gov) like 503s. On 2026-12-13 and 12-14 the listing answered 525 at about 10:07 UTC, which failed the source at once
- `ingest-cron`: retry failed sources up to three times, waiting 5, 15 and 25 minutes before each retry pass, instead of once after 5 minutes. On 2026-12-14 loc.gov was still answering 503 at the 5-minute retry, and the run exited non-zero
- Ingest: roll back the session when a source fails, so a database error in one source no longer fails every source after it, and check pooled connections before use (`pool_pre_ping`), since the cron now waits up to 25 minutes between passes

## 2026-12-07

- Fix the LoC empty-listing retry from 2026-11-27, which couldn't work: Cloudflare caches `loc.gov/careers/?fo=json` for 5 minutes (`max-age=300`), empty answers included, so the 30s and 60s refetches got the same cached empty listing back. That's how the 2026-12-07 `ingest-cron` run failed. Retries now add a `nocache=<timestamp>` query parameter, which misses the cache and reaches loc.gov
- LoC: retry 502, 503 and 504 responses the way 429s already were. loc.gov answers "We're swamped and our servers are down" (503) under load, and that used to fail the source at once
- `ingest-cron`: a source that errors or unexpectedly returns 0 jobs gets one more try 5 minutes after the first pass, and the run exits non-zero only if it fails again

## 2026-12-04

- Fix the Job Postings structured data Search Console flagged (missing `jobLocation` and `datePosted`, which kept job pages out of Google's job search). On the 439 open jobs, 400 now get complete JobPosting markup; the rest get none rather than invalid markup
  - Domewatch: its feed leaves `jobLocation` empty on almost every job, so the adapter reads the location from what the posting says about the position's own office: a district title, or "for her ... district office", is in the member's state; "for his Washington, D.C. office" or "based in Washington, D.C.", or committee, caucus or leadership staff, is in Washington, DC. Passing mentions ("travel to Washington, D.C.", "coordinate with the district office") don't count, and anything else stays unknown
  - The jobs API returns `first_seen_at`, and the job page uses it for `datePosted` when the source gives no posting date (HVAPS, CSOD)
  - The markup (`apps/web/src/lib/job-posting.ts`) splits the location into city, state and country (several places for "Austin, Dallas, or Houston, Texas" or a semicolon list; telecommute only for fully remote jobs), adds `validThrough` and `employmentType` where known, drops null salary bounds, uses the HTML description, and is left off closed jobs and jobs with no known location or date

## 2026-12-03

- HVAPS: when the parser can't find a new listing's title or office ("Unknown Position", "U.S. House of Representatives"), ask OpenAI's GPT-6.1 Terra at high reasoning effort via OpenRouter (`app/ingest/llm_hvaps_extractor.py`; about a cent a call). `scripts/eval_hvaps_llm.py` measures it on the fixture listings. The answer is used only if it comes from the listing's hiring sentence ("<office> seeks <title> ..."): the office must be that sentence's subject (a sitting member named by first and last name, or by a title and a last name no other member shares; a known House or joint committee; a member-elect's full name; or a caucus, coalition, leadership or support office), and the title must come right after the verb. Anything else is dropped and the parser's fallback stays. Only new listings are sent, once per run; an existing listing keeps the answer it already has across the daily re-ingest
- Switch the salary-extraction fallback from Claude Haiku 5.5 to Meta's Muse Ember on OpenRouter. Muse Ember scores about the same on Artificial Analysis's Intelligence Index (36.0 vs 36.5) at the same token price ($0.10 / $0.50 per 1M) but uses about a third of the tokens. Both fallbacks now ask for a strict JSON schema through a shared request helper
- HVAPS: name the committee, caucus or member-elect that posted a listing instead of falling back to "U.S. House of Representatives". Of the 84 open HVAPS listings on 2026-12-03, about 55 had the generic employer; now 2 do (both anonymous postings)
  - Committee staff jobs use the resume bank's spelling plus the party, e.g. "House Energy and Commerce Committee - Democrats", so the Committee and Party filters pick them up, and cross-source dedup now treats two spellings of the same committee's staff as one office
  - Titles: read "TITLE:" lines, skip a committee name or "CMT Counsel Posting" sitting where a title would be, and handle lowercase roles ("seeks counsels and professional staff members"). When a committee posts one title for several subcommittees, the title names the subcommittee ("Counsel or Professional Staff Member, Aviation Subcommittee")
  - New regression fixture with every listing open on 2026-12-03 and its expected title and employer
- Serve a real `robots.txt` and `sitemap.xml` on hill-jobs.org. Both used to return the homepage HTML, so search engines had no sitemap. The web Worker now builds `/sitemap.xml` from a new `GET /api/sitemap-jobs` endpoint (slugs of every job that isn't closed), and `robots.txt` keeps crawlers out of the personal `/preferences/` and `/subscribe/confirm/` links
  - The Worker now runs before static assets (`run_worker_first`), since the single-page fallback would otherwise answer `/sitemap.xml` with `index.html`

## 2026-11-30

- Retry a CSOD career-site listing that times out while loading (up to 3 tries, 30s apart). On 2026-11-29 house.csodfed.com stalled for about a minute, so the House CAO and Clerk listings timed out and that day's `ingest-cron` run failed

## 2026-11-27

- Retry the Library of Congress listing (after 30s, then 60s) when loc.gov answers with no results. On 2026-11-27 it returned an empty but successful response at 10:06 UTC, which failed that day's `ingest-cron` run and skipped LoC's update; the same listing had 17 jobs an hour later

## 2026-11-07

- Update Playwright from 1.58.0 to 1.64.1. GitHub's `ubuntu-latest` runner moved to Ubuntu 26.04, which 1.58 can't install Chromium on, so the Test workflow failed on every push to `main` before any test ran
- Limit the Test workflow to 25 minutes, and have the live Library of Congress test fetch 3 job detail pages instead of all of them. loc.gov throttles GitHub's runners, which held a live run for 50+ minutes
- Switch the salary-extraction fallback from Gemini 3.1 Flash-Lite (preview) to Claude Haiku 5.5 on OpenRouter: higher Artificial Analysis Intelligence Index score and lower price ($0.10 / $0.50 per 1M tokens, from $0.25 / $1.50)

## 2026-11-06

- Group the Organization filter into nine top-level organizations (U.S. Senate, U.S. House of Representatives, Architect of the Capitol, CBO, GAO, GPO, Library of Congress, U.S. Capitol Police, Congressional Commissions) instead of every office name a source uses
  - Support offices (Clerk, CAO, Sergeant at Arms, Secretary of the Senate) and committee staff belong to their chamber; jobs show the organization with the office beneath it
  - Members get their own `member` filter, so spelling variants of one member's office are one choice, grouped into senators and representatives
  - The Committee filter now includes the committee's own staff jobs ("Finance - Democrats", "House Armed Services Committee"), not just jobs in its members' offices
  - Alert subscriptions that saved a member as their organization move to the member filter; old links and alerts naming a single office still match it exactly
- Fix the party, state and committee filters missing member offices whose names didn't exactly match the lookup table; 20 open jobs had no party, about 12% of Democratic listings
  - The member table is now generated from unitedstates/congress-legislators by `apps/api/scripts/generate_member_data.py`. The old one filed about 100 senators under "Rep.", so "Senator Andy Kim" or "Senator Christopher A. Coons" never matched, and it was missing members who joined since (Rep. Analilia Mejia)
  - Member names are matched by chamber, last name and first name, ignoring accents, middle initials, suffixes and nicknames ("Rep. Emanuel Cleaver, II", "Senator Dick Durbin", "Senator Richard Blumenthal, Senate Judiciary Committee")
  - Committee staff jobs get their party from their name ("Finance - Democrats", "Democratic Staff of the Committee on Rules"), and every House Democrats resume bank listing counts as Democratic

## 2026-10-20

- Add a `manual` source for jobs no adapter reads, kept in `apps/api/app/data/manual_jobs.py` and synced by the daily ingest like any other source
  - First entry: Rep. Nathaniel Moran's Artificial Intelligence Policy Fellow, announced only in a press release
  - An HVAPS or Domewatch listing with the same office and title is skipped as a duplicate, and a manual entry skips one already on the site

## 2026-10-18

- Fix the House and Capitol Police (CSOD) scraper reading only the first page of a career site's jobs (25 per page)
  - Green & Gold has 33 openings; the 8 on page 2 went unseen and would have been closed as missing, and new jobs landing on page 2 were never added
  - Every page now comes from the site's own job-search requests, and a listing that reads fewer jobs than the site's count is an error instead of a partial list that closes the rest
- Fix the daily ingest failing when the Clerk's or Sergeant at Arms' career site has no openings
  - The House and Capitol Police (CSOD) scraper now reads each site's own job count, so a site with no openings is a successful run with 0 jobs instead of a failure
  - A CSOD page that doesn't load, or doesn't show the jobs its count reports, is now reported as an error instead of silently returning no jobs
  - Stale jobs from a site with no openings now get closed like any other source's missing jobs; the Clerk and Sergeant at Arms each still showed one old job as open
- Fix the weekly newsletter leaving out listings with no posting date: all 26 HVAPS and 59 House and Capitol Police (CSOD) listings, 85 of 311 open jobs, never reached any subscriber
  - A job is new when Hill Jobs first saw it, or it was (re)posted, in the past week, so undated and late-ingested listings are included from now on. Undated listings already on the site aren't new, so they're reached through the digest's new link instead
  - When more than 100 jobs match, the digest no longer drops undated listings first
  - The site's "Date posted" filter dates undated listings by when they were first seen instead of hiding them
- Save the "Date posted" choice on the subscribe and preferences pages; it was shown but ignored
  - "Last 30 days" gets every open job posted in the last 30 days each week, the same list the site shows for those filters
  - "Last 7 days" gets the week's new jobs, like no choice; "Older than 30 days" isn't offered for alerts
- Each digest links to the site's search with the subscriber's filters ("See all 8 open jobs matching your filters"), since the email only lists new jobs

## 2026-10-15

- Redraw the hero's Capitol dome from an 1897 Library of Congress photo; the top looked like a candle
  - The Statue of Freedom is a robed figure with a shield and crested helmet, standing on a globe; her glint now fades out instead of leaving a flame-like glow
  - Taller lantern with six columns and a bell-shaped cap; lower dome shell with a row of windows; shorter drum
  - Columns and windows crowd toward the edges of the dome and its rings curve, as seen from the ground

## 2026-10-14

- Add Capitol motion graphics to the site
  - Home page hero: a gold line drawing of the Capitol's west front draws itself on the first visit (about 3 seconds), the Statue of Freedom glints, and flags rise and ripple over the Senate and House wings
  - Matching accents: the header logo is a dome that draws itself and glints on hover, loading spinners are a dome drawing itself, and job cards get a gold line along the top on hover
  - Respects reduced-motion settings; plain SVG and CSS, no new dependencies

## 2026-10-13

- Fix HVAPS job titles: 38 of 65 open listings had a section header, "Unknown Position" or a sentence fragment as their title (e.g. "SUMMARY:", "self- starter", "communications team")
  - Section headers ("SUMMARY:", "POSITION OVERVIEW", "Requirements:") are skipped; "POSITION OPENING: DISTRICT DIRECTOR" becomes "District Director"
  - New phrasings: "opening for an <Title>", "The <Title> serves/supports/will", "for a paid Spring 2027 internship position", "to serve as <Title>" without an article
  - Lowercase fragments are only titles when they name a job ("press intern" → "Press Intern"); internship titles include their term ("Fall 2026 Interns")
  - Existing rows get the new titles on the next ingest (matched by MEM number, so no duplicates)
- Run unit tests on pull requests; live scrape tests still run only on pushes to main and manual runs

## 2026-10-12

- Fix job categories: 142 of 342 open jobs were in the wrong one (e.g. 147 "Communications" jobs, mostly interns and staff assistants)
  - Descriptions no longer decide the category from incidental words like "communication skills", "legal requirements" or "security clearance"
  - Office and facilities titles (interns, staff assistants, schedulers, caseworkers, trades) are Operations; Capitol Police jobs are always Security
  - Rule-order fixes ("Consumer Protection" policy advisor, "Business Systems Analyst") and `IT` is matched case-sensitively
  - Existing jobs are re-categorized whenever ingestion sees them again
- Turn on the weekly job-alert newsletter (#41 shipped the signup flow, but the sender never ran)
  - New `newsletter-cron` Railway service, Mondays 11:30 UTC
  - Fix `send_newsletter.py` imports, add `--dry-run`, mask subscriber emails in logs, add tests
  - Escape scraped job titles and office names in digest emails
  - Group digest jobs by category, then list them alphabetically by title (was newest first)

## 2026-10-11

- Rewrite Library of Congress adapter to use loc.gov's JSON API; the HTML career pages now sit behind a Cloudflare challenge
  - Recognizes all vacancy-number spellings in titles, keeps the old title format so existing rows still match
  - Paces detail requests and retries on 429 rate limits
- LoC adapter also retries dropped connections, with a 20s per-request timeout (loc.gov sometimes stalls mid-response)

## 2026-10-10

- Move daily ingestion from GitHub Actions to a Railway cron service (`ingest-cron`)
  - GitHub had disabled the scheduled workflow on 2026-08-04 for repo inactivity, freezing the site
  - Cron now covers all 13 sources, including CSOD (Chromium via `INSTALL_CHROMIUM` build arg) and HVAPS email
  - A source returning 0 jobs is recorded as `empty`, not `success`, so failed scrapes can't close its open jobs
  - GitHub workflow is now tests-only
- Point CBO adapter at `cbo.clayhr.com`; the old `cbo.bizmerlin.net` host now serves a mismatched TLS certificate

## 2026-06-05

- Repo activity ping to keep scheduled GitHub Actions (House jobs ingestion) running

## 2026-03-23

- Add GAO, GPO, and CBO ingestion adapters (#46)
  - GAO and GPO via USAJobs API (agency codes LG00, LP00)
  - CBO via BizMerlin/ClayHR REST API
  - Refactor USAJobs adapter into generic, config-driven `UsajobsAdapter`
  - Wire new sources into all ingest paths (API route, cron job, scrape script)

## 2026-03-19

- Revert Senate adapter to httpx with improved rate-limit handling (#45)
- Use Playwright for Senate detail fetching to bypass 403s (#44)
- Add retry-with-backoff for Senate API rate limiting (#43)

## 2026-03-17

- Add weekly email newsletter feature (#41)
- Fetch full job descriptions from Senate detail API endpoint (#42)

## 2026-03-16

- Add custom domain routing for hill-jobs.org (#40)
- Fix member party lookup mismatches and improve HVAPS title extraction (#39)
- Remove hardcoded Postgres credentials from CLAUDE.md (#38)
- Improve HVAPS PDF parser for internship listings (#37)
- Fix HVAPS email subject MIME decoding in scraper test (#36)

## 2026-03-12

- Add scraping pipeline: 10 sources, GitHub Action, HVAPS email adapter (#33)
- Add database upsert step to GitHub Action with LLM salary extraction (#34)
- Stop storing scraped data in git — DB is source of truth (#35)

## 2026-03-11

- Make frontend LLM-readable: add labels, JSON-LD schema, and a11y improvements (#32)
- Add daily scheduled ingestion via Railway cron job (#31)
- Split committee and subcommittee into separate filters (#30)
- Search all fields: title, organization, location, description (#29)

## 2026-03-10

- Deduplicate organizations endpoint by name (#28)
- Resolve HVAPS member names to canonical MEMBER_PARTIES names (#27)
- Enrich CSOD jobs with detail page data (#26)
- Implement HVAPS PDF ingestion with cross-source dedup (#25)
- Add House CSOD career sites (CAO, Clerk, SAA, Green & Gold) (#24)

## 2026-03-09

- Add organization and committee filters to job search (#22)
- Add salary filter to job search (#21)
- Wire LLM salary extraction into ingestion pipeline (#18, #19)
- Add LLM-based salary extraction with Gemini Flash Lite via OpenRouter (#17)

## 2026-03-08

- Normalize Office of Congresswoman/Congressman names to Rep. format (#16)
- Update source_organization on re-ingestion (#15)
- Add full Congress member lookup table from Congress.gov API (#13)
- Use individual hiring org names for House Dems Resume Bank jobs (#12)
- Organize filters by chamber and show party affiliation for senators (#10)
- Add House Democrats Resume Bank adapter (#9)

## 2026-03-07

- Add FAQ section to homepage (#8)
- Split members into separate filter dropdown (#7)
- Build Cloudflare Workers React frontend for Hill Jobs (#5)
- Configure Railway to build from apps/api Dockerfile (#4)
- Add scraping, search API, and ingestion pipeline (#3)
- Add database layer and Railway deployment infrastructure (#2)
- Scaffold FastAPI backend with job schemas and tests (#1)
