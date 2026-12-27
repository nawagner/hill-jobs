"""Live scrape tests — hit real sites, confirm we get jobs back.

Run with:  pytest -m live
These will fail if a site is down or changed its structure.
"""

import os
from pathlib import Path

import pytest
import httpx

from app.ingest.adapters.senate import SenateAdapter
from app.ingest.adapters.loc import LocAdapter
from app.ingest.adapters.house_dems_resumebank import HouseDemsResumebankAdapter
from app.ingest.adapters.cbo_bizmerlin import CboBizmerlinAdapter
from app.ingest.adapters.csod import (
    CsodAdapter,
    HOUSE_CAO_CONFIG,
    HOUSE_GREEN_GOLD_CONFIG,
    USCP_CONFIG,
)
from app.ingest.adapters.hvaps_email import HvapsEmailAdapter

pytestmark = pytest.mark.live


@pytest.fixture(scope="module")
def http_client():
    with httpx.Client(timeout=60.0) as client:
        yield client


@pytest.fixture(scope="module")
def senate_jobs(http_client):
    return SenateAdapter().fetch_jobs(http_client)


# Detail pages for a few jobs only: loc.gov throttles GitHub's runners, and
# fetching every detail page stalled the live run for 50+ minutes in Nov 2026.
LOC_LIVE_DETAILS = 3


@pytest.fixture(scope="module")
def loc_jobs(http_client):
    return LocAdapter(max_details=LOC_LIVE_DETAILS).fetch_jobs(http_client)


@pytest.fixture(scope="module")
def house_dems_jobs(http_client):
    return HouseDemsResumebankAdapter().fetch_jobs(http_client)


@pytest.fixture(scope="module")
def csod_chromium():
    """Use the Chromium that Claude Code's cloud containers link in
    PLAYWRIGHT_BROWSERS_PATH, which may not be the build Playwright pins.
    Elsewhere there's no such link and Playwright's own build is used."""
    linked = Path(os.environ.get("PLAYWRIGHT_BROWSERS_PATH", "")) / "chromium"
    with pytest.MonkeyPatch.context() as mp:
        if linked.is_absolute() and linked.is_file() and not os.environ.get("CSOD_CHROMIUM_PATH"):
            mp.setenv("CSOD_CHROMIUM_PATH", str(linked))
        yield


@pytest.fixture(scope="module")
def csod_house_cao_jobs(http_client, csod_chromium):
    return CsodAdapter(HOUSE_CAO_CONFIG).fetch_jobs(http_client)


@pytest.fixture(scope="module")
def csod_green_gold_jobs(http_client, csod_chromium):
    return CsodAdapter(HOUSE_GREEN_GOLD_CONFIG).fetch_jobs(http_client)


@pytest.fixture(scope="module")
def csod_uscp_jobs(http_client, csod_chromium):
    return CsodAdapter(USCP_CONFIG).fetch_jobs(http_client)


# ── Senate ──────────────────────────────────────────────────────────────


def test_senate_got_jobs(senate_jobs):
    assert len(senate_jobs) > 0, "Senate returned no jobs"


def test_senate_fields(senate_jobs):
    job = senate_jobs[0]
    assert job.title
    assert job.source_job_id
    assert job.source_url
    assert job.source_system == "senate-webscribble"


# ── Library of Congress ─────────────────────────────────────────────────


def test_loc_got_jobs(loc_jobs):
    assert len(loc_jobs) > 0, "LoC returned no jobs"


def test_loc_fields(loc_jobs):
    job = loc_jobs[0]
    assert job.title
    assert job.source_url
    assert job.source_system == "loc-careers"


def test_loc_detail_pages_still_parse(loc_jobs):
    # Catches a change to the detail JSON, which carries the salary.
    detailed = loc_jobs[:LOC_LIVE_DETAILS]
    assert any(j.salary_min or j.salary_max for j in detailed), (
        "No salary from any LoC detail page; the detail JSON may have changed"
    )


# ── House Dems Resume Bank ──────────────────────────────────────────────


def test_house_dems_got_jobs(house_dems_jobs):
    assert len(house_dems_jobs) > 0, "House Dems Resume Bank returned no jobs"


def test_house_dems_fields(house_dems_jobs):
    job = house_dems_jobs[0]
    assert job.title
    assert job.source_job_id
    assert job.source_system == "house-dems-resumebank"


# ── CBO BizMerlin ─────────────────────────────────────────────────────


@pytest.fixture(scope="module")
def cbo_jobs(http_client):
    return CboBizmerlinAdapter().fetch_jobs(http_client)


def test_cbo_got_jobs(cbo_jobs):
    assert len(cbo_jobs) > 0, "CBO BizMerlin returned no jobs"


def test_cbo_fields(cbo_jobs):
    job = cbo_jobs[0]
    assert job.title
    assert job.source_job_id
    assert job.source_url
    assert job.source_system == "cbo-bizmerlin"
    assert job.source_organization == "Congressional Budget Office"


# ── CSOD House CAO ─────────────────────────────────────────────────────


def test_csod_house_cao_loads(csod_house_cao_jobs):
    """The CAO sometimes has no openings (none from 2026-12-01 to 12-10), so an
    empty list is fine: the adapter raises unless the site itself reports 0."""
    for job in csod_house_cao_jobs:
        assert job.title
        assert job.source_job_id
        assert job.source_url
        assert job.source_system == "csod-house-cao"


# ── CSOD House Green & Gold ────────────────────────────────────────────
# Same host as the CAO, Clerk and SAA sites, but it always has openings.


def test_csod_green_gold_got_jobs(csod_green_gold_jobs):
    assert len(csod_green_gold_jobs) > 0, "CSOD Green & Gold returned no jobs"


def test_csod_green_gold_fields(csod_green_gold_jobs):
    job = csod_green_gold_jobs[0]
    assert job.title
    assert job.source_job_id
    assert job.source_url
    assert job.source_system == "csod-house-green-gold"


def test_csod_green_gold_enriched(csod_green_gold_jobs):
    """At least one job should have description from the detail page."""
    enriched = [j for j in csod_green_gold_jobs if j.description_text]
    assert len(enriched) > 0, "No Green & Gold jobs got detail enrichment"


# ── CSOD USCP ──────────────────────────────────────────────────────────


def test_csod_uscp_got_jobs(csod_uscp_jobs):
    assert len(csod_uscp_jobs) > 0, "CSOD USCP returned no jobs"


def test_csod_uscp_fields(csod_uscp_jobs):
    job = csod_uscp_jobs[0]
    assert job.title
    assert job.source_job_id
    assert job.source_system == "csod-uscp"


# ── HVAPS Email ───────────────────────────────────────────────────────


@pytest.fixture(scope="module")
def gmail_password():
    """The HVAPS inbox's app password. Skips without one, except in GitHub
    Actions, where a missing secret must not turn these tests off unnoticed."""
    password = os.environ.get("GMAIL_APP_PASSWORD", "").replace(" ", "")
    if not password:
        if os.environ.get("GITHUB_ACTIONS"):
            pytest.fail("GMAIL_APP_PASSWORD secret is missing or empty")
        pytest.skip("GMAIL_APP_PASSWORD not set")
    return password


@pytest.fixture(scope="module")
def hvaps_jobs(http_client, gmail_password):
    return HvapsEmailAdapter().fetch_jobs(http_client)


def test_hvaps_got_jobs(hvaps_jobs):
    assert len(hvaps_jobs) > 0, "HVAPS email adapter returned no jobs"


def test_hvaps_fields(hvaps_jobs):
    job = hvaps_jobs[0]
    assert job.title
    assert job.source_job_id
    assert job.source_url
    assert job.source_system == "house-hvaps"


def test_hvaps_pdf_urls_are_govdelivery(hvaps_jobs):
    """Catch if PDF hosting changes away from govdelivery CDN."""
    for job in hvaps_jobs:
        assert "content.govdelivery.com" in job.source_url, (
            f"PDF URL format changed — expected govdelivery CDN, got: {job.source_url}"
        )


def test_hvaps_has_mem_ids(hvaps_jobs):
    """Catch if HVAPS changes their MEM-XXX-XX ID format."""
    mem_jobs = [j for j in hvaps_jobs if j.source_job_id and j.source_job_id.startswith("MEM-")]
    assert len(mem_jobs) > 0, (
        "No jobs with MEM-XXX-XX IDs found — HVAPS PDF format may have changed"
    )


# ── HVAPS Email Format (canary tests) ────────────────────────────────
# These validate our assumptions about the email/inbox so we know fast
# if something changes upstream (sender, subject, URL structure).


@pytest.fixture(scope="module")
def hvaps_email_metadata(gmail_password):
    """Raw email metadata from the inbox — checks format without parsing PDFs."""
    import imaplib
    import email as emaillib

    user = os.environ.get("GMAIL_ADDRESS", "")

    mail = imaplib.IMAP4_SSL("imap.gmail.com")
    mail.login(user, gmail_password)
    mail.select("INBOX", readonly=True)

    status, data = mail.search(
        None, '(SUBJECT "House of Representatives Vacancy Announcement Bulletin")'
    )
    msg_ids = data[0].split() if data[0] else []
    if not msg_ids:
        mail.logout()
        pytest.skip("No HVAPS emails in inbox")

    # Fetch the most recent one
    status, msg_data = mail.fetch(msg_ids[-1], "(RFC822)")
    msg = emaillib.message_from_bytes(msg_data[0][1])

    # Get HTML body
    html = ""
    for part in msg.walk():
        if part.get_content_type() == "text/html":
            html = part.get_payload(decode=True).decode("utf-8", errors="replace")
            break

    mail.logout()
    return {"subject": msg["Subject"], "from": msg["From"], "html": html}


def test_hvaps_email_subject_format(hvaps_email_metadata):
    """Alert if the bulletin subject line changes."""
    from email.header import decode_header

    raw_subj = hvaps_email_metadata["subject"]
    # Decode MIME-encoded headers (e.g. =?US-ASCII?Q?...?=)
    parts = decode_header(raw_subj)
    subj = "".join(
        part.decode(enc or "utf-8") if isinstance(part, bytes) else part
        for part, enc in parts
    )
    assert "Vacancy Announcement Bulletin" in subj, (
        f"HVAPS email subject changed — got: {subj!r}"
    )


def test_hvaps_email_has_tracking_pdf_links(hvaps_email_metadata):
    """Alert if govdelivery stops wrapping PDF links in tracking URLs."""
    import re
    from app.ingest.adapters.hvaps_email import _TRACKING_PDF_RE

    html = hvaps_email_metadata["html"]
    matches = _TRACKING_PDF_RE.findall(html)
    assert len(matches) >= 1, (
        "No govdelivery tracking PDF links found in email HTML. "
        "The link format may have changed. Check the email source."
    )


def test_hvaps_email_has_two_pdfs(hvaps_email_metadata):
    """Each bulletin should have Members + Internships PDFs."""
    from app.ingest.adapters.hvaps_email import _TRACKING_PDF_RE

    html = hvaps_email_metadata["html"]
    matches = _TRACKING_PDF_RE.findall(html)
    assert len(matches) >= 2, (
        f"Expected 2 PDF links (Members + Internships), found {len(matches)}. "
        "Email format may have changed."
    )
