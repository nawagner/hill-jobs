"""Library of Congress careers adapter.

loc.gov's HTML career pages sit behind a Cloudflare bot challenge, but the
JSON view of the same pages (``?fo=json``) is open to non-browser clients.
Don't send a browser User-Agent here (e.g. via ``fetch_page``): that is what
triggers the challenge.
"""

import logging
import re
import time
from datetime import datetime

import httpx
from bs4 import BeautifulSoup

from app.schemas.ingest import SourceJob

logger = logging.getLogger(__name__)

LISTING_URL = "https://www.loc.gov/careers/?fo=json"
SOURCE_SYSTEM = "loc-careers"
SOURCE_ORG = "Library of Congress"
DEFAULT_LOCATION = "Washington, DC"
MAX_PAGES = 10
# loc.gov rate-limits its JSON API (429), so pace the per-job detail requests.
DETAIL_DELAY_SECONDS = 1.0
# Under load loc.gov sometimes stalls mid-response; fail fast and retry.
REQUEST_TIMEOUT_SECONDS = 20.0
# 429 is rate limiting; 502/503/504 are loc.gov's "We're swamped and our
# servers are down" pages, which usually clear within a minute. 520-526 are
# Cloudflare's "origin unreachable" errors: on 2026-12-13 and 12-14 the listing
# answered 525 (TLS handshake with loc.gov failed) while loc.gov restarted.
RETRYABLE_STATUS = {429, 502, 503, 504, *range(520, 527)}
# loc.gov occasionally answers the listing with a 200 and no results while it
# is struggling (it did on 2026-11-27, when the same listing had 17 jobs an hour
# later). The library always has openings, so wait and refetch before
# reporting an empty source.
EMPTY_LISTING_RETRY_DELAYS = (30.0, 60.0)
# Cloudflare caches the listing for 5 minutes (Cache-Control: max-age=300),
# empty answers included, so a plain refetch gets the same cached empty
# listing back. Retries add a throwaway query parameter to reach loc.gov itself.
CACHE_BUSTER_PARAM = "nocache"

# Titles end with the vacancy number in a few spellings:
# "(Vacancy#: VAR003371)", "(Vacancy#:VAR003462)", "(Vacancy#VAR003461)"
_VACANCY_RE = re.compile(r"\s*\(\s*Vacancy\s*#?\s*:?\s*([^)]+?)\s*\)\s*$", re.IGNORECASE)
_MONEY_RE = re.compile(r"[\d,]+(?:\.\d+)?")


class LocAdapter:
    source_system = SOURCE_SYSTEM

    def __init__(self, detail_delay: float = DETAIL_DELAY_SECONDS, max_details: int | None = None):
        self.detail_delay = detail_delay
        # Fetch detail pages (salary, location, full posting) for at most this
        # many jobs; None fetches all. The live test caps it, since loc.gov
        # throttles GitHub's runners hard enough to stall a full run for an hour.
        self.max_details = max_details

    def fetch_jobs(self, client: httpx.Client) -> list[SourceJob]:
        results = _fetch_listing(client)
        for delay in EMPTY_LISTING_RETRY_DELAYS:
            if results:
                break
            logger.warning("LOC listing returned no results; retrying in %.0fs", delay)
            time.sleep(delay)
            results = _fetch_listing(client, bust_cache=True)

        jobs = parse_results(results)
        detailed = jobs if self.max_details is None else jobs[: self.max_details]
        for i, job in enumerate(detailed):
            if i and self.detail_delay:
                time.sleep(self.detail_delay)
            try:
                apply_detail(job, _get_json(client, _json_url(job.source_url)))
            except Exception:
                logger.exception("Failed to fetch LOC detail for %s", job.source_url)
        return jobs


def _fetch_listing(client: httpx.Client, bust_cache: bool = False) -> list[dict]:
    results: list[dict] = []
    url = LISTING_URL
    for _ in range(MAX_PAGES):
        data = _get_json(client, _cache_busted(url) if bust_cache else url)
        results.extend(data.get("results") or [])
        url = (data.get("pagination") or {}).get("next")
        if not url:
            break
    return results


def _cache_busted(url: str) -> str:
    stamp = time.time_ns()
    return f"{url}{'&' if '?' in url else '?'}{CACHE_BUSTER_PARAM}={stamp}"


def _get_json(client: httpx.Client, url: str, retries: int = 3) -> dict:
    for attempt in range(retries):
        last = attempt == retries - 1
        try:
            resp = client.get(url, follow_redirects=True, timeout=REQUEST_TIMEOUT_SECONDS)
        except httpx.TransportError:
            # Dropped connections and stalled responses (RemoteProtocolError, ReadTimeout).
            if last:
                raise
            time.sleep(2.0 ** (attempt + 2))
            continue
        if resp.status_code in RETRYABLE_STATUS and not last:
            time.sleep(_retry_delay(resp, attempt))
            continue
        resp.raise_for_status()
        return resp.json()
    return {}


def _retry_delay(resp: httpx.Response, attempt: int) -> float:
    try:
        return min(float(resp.headers["Retry-After"]), 60.0)
    except (KeyError, ValueError):
        return 2.0 ** (attempt + 2)


def _json_url(url: str) -> str:
    return f"{url}{'&' if '?' in url else '?'}fo=json"


def parse_results(results: list[dict]) -> list[SourceJob]:
    jobs: list[SourceJob] = []
    for result in results:
        try:
            job = _parse_result(result)
            if job:
                jobs.append(job)
        except Exception:
            logger.exception("Failed to parse LOC result %s", result.get("url"))
    return jobs


def _parse_result(result: dict) -> SourceJob | None:
    item = result.get("item") or {}
    url = result.get("url")
    title = (result.get("title") or "").strip()
    if not url or not title:
        return None

    source_job_id = None
    match = _VACANCY_RE.search(title)
    if match:
        source_job_id = match.group(1)
        title = title[: match.start()].strip()

    # Same "Title (GS-11)" format the HTML scraper produced, so existing rows
    # without a vacancy number keep matching by slug.
    grade = (item.get("grade") or "").strip()
    if grade:
        title = f"{title} ({grade})"

    article = item.get("article") or ""
    subject = result.get("subject") or []

    return SourceJob(
        source_system=SOURCE_SYSTEM,
        source_organization=SOURCE_ORG,
        source_job_id=source_job_id,
        source_url=url,
        title=title,
        description_html=article,
        description_text=_html_to_text(article),
        location_text=DEFAULT_LOCATION,
        employment_type=_employment_type(subject),
        posted_at=_parse_datetime(item.get("opening_date")),
        closing_at=_parse_datetime(item.get("closing_date")),
        raw_payload={
            "source_url": url,
            "vacancy_id": source_job_id,
            "availability": item.get("availability"),
            "grade": grade or None,
            "series": item.get("series"),
            "telework_eligibility": item.get("telework_eligibility"),
            "organization_unit": item.get("lc_organization_unit"),
        },
    )


def apply_detail(job: SourceJob, data: dict) -> None:
    """Fill salary, duty location and the full posting from a detail page's JSON."""
    item = data.get("item") or {}

    salary_min = _parse_money(item.get("minimum_salary"))
    salary_max = _parse_money(item.get("maximum_salary"))
    if salary_min or salary_max:
        job.salary_min = salary_min
        job.salary_max = salary_max
        # Wage-grade (WG/WL) postings list hourly rates.
        job.salary_period = "hourly" if (salary_max or salary_min) < 1000 else "yearly"

    if item.get("duty_location"):
        job.location_text = item["duty_location"]

    article = item.get("article") or ""
    text = _html_to_text(article)
    if len(text) > len(job.description_text):
        job.description_html = article
        job.description_text = text


def _parse_money(value: str | None) -> float | None:
    if not value:
        return None
    match = _MONEY_RE.search(value)
    return float(match.group().replace(",", "")) if match else None


def _parse_datetime(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        return datetime.fromisoformat(value)
    except ValueError:
        return None


def _employment_type(subject: list[str]) -> str | None:
    # e.g. ["permanent"] -> "Permanent", ["nte 120 days", "detail"] -> "NTE 120 days, Detail"
    terms = [s[:1].upper() + s[1:] for s in subject if s]
    return ", ".join(terms).replace("Nte ", "NTE ") or None


def _html_to_text(html: str) -> str:
    if not html:
        return ""
    return BeautifulSoup(html, "lxml").get_text("\n", strip=True)
