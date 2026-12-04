import logging
import re
from datetime import datetime, timezone

import httpx
from bs4 import BeautifulSoup

from app.data.members import find_member
from app.data.states import STATE_NAMES
from app.schemas.ingest import SourceJob

logger = logging.getLogger(__name__)

API_URL = "https://resumebank.domewatch.us/api/v4/jobs"
SOURCE_SYSTEM = "house-dems-resumebank"
SOURCE_ORG = "House Democrats"
BASE_JOB_URL = "https://resumebank.domewatch.us/jobs/"


class HouseDemsResumebankAdapter:
    source_system = SOURCE_SYSTEM

    def fetch_jobs(self, client: httpx.Client) -> list[SourceJob]:
        resp = client.get(API_URL)
        resp.raise_for_status()
        data = resp.json()
        logger.info("House Dems Resume Bank API: found %d listings", len(data))
        return parse_jobs(data)


def parse_jobs(data: list[dict]) -> list[SourceJob]:
    jobs: list[SourceJob] = []
    for item in data:
        try:
            jobs.append(_parse_job(item))
        except Exception:
            logger.exception(
                "Failed to parse House Dems job: %s", item.get("id")
            )
    return jobs


def _parse_job(item: dict) -> SourceJob:
    desc_html = item.get("description", "")
    desc_text = BeautifulSoup(desc_html, "html.parser").get_text(
        separator=" ", strip=True
    )

    salary_min, salary_max, salary_period = _extract_salary(item)

    org = _extract_org(item)

    return SourceJob(
        source_system=SOURCE_SYSTEM,
        source_organization=org,
        source_job_id=str(item["id"]),
        source_url=f"{BASE_JOB_URL}{item['id']}",
        title=item["title"],
        description_html=desc_html,
        description_text=desc_text,
        location_text=(
            _parse_location(item.get("jobLocation") or {})
            or infer_location(item["title"], desc_text, org)
        ),
        employment_type=_normalize_employment_type(item.get("employmentType")),
        posted_at=_parse_datetime(item.get("createdAt")),
        closing_at=_parse_datetime(item.get("validThrough")),
        salary_min=salary_min,
        salary_max=salary_max,
        salary_period=salary_period,
        raw_payload=item,
    )


def _extract_org(item: dict) -> str:
    """Extract the hiring organization name from the job payload.

    The API returns names like "Mullin, Kevin - Rep." for individual members
    and plain names like "House Rules Committee" for committees/caucuses.
    Member names are converted to "Rep. First Last" format.
    """
    ho = item.get("hiringOrganization", {})
    name_obj = ho.get("name", {})
    text = name_obj.get("text", "") if isinstance(name_obj, dict) else str(name_obj)
    if not text:
        return SOURCE_ORG

    # "Last, First - Rep." → "Rep. First Last"
    if text.endswith(" - Rep."):
        name_part = text[: -len(" - Rep.")]
        parts = name_part.split(", ", 1)
        if len(parts) == 2:
            return f"Rep. {parts[1]} {parts[0]}"
        return f"Rep. {name_part}"

    # "Office of Congresswoman/Congressman First Last" → "Rep. First Last"
    for prefix in ("Office of Congresswoman ", "Office of Congressman "):
        if text.startswith(prefix):
            return f"Rep. {text[len(prefix):]}"

    return text


def _extract_salary(item: dict) -> tuple[float | None, float | None, str | None]:
    base_salary = item.get("baseSalary")
    if not base_salary or not isinstance(base_salary, dict):
        return None, None, None
    value_obj = base_salary.get("value", {})
    if not isinstance(value_obj, dict):
        return None, None, None
    raw_val = str(value_obj.get("value", "")).strip()
    if not raw_val:
        return None, None, None

    unit = value_obj.get("unitText", "")
    period = "hourly" if unit == "HOUR" else "yearly"

    # Clean dollar signs, commas, whitespace
    cleaned = raw_val.replace("$", "").replace(",", "").strip()
    if not cleaned or cleaned.upper() == "N/A":
        return None, None, None

    # Handle range formats: "55000 - 65000", "60000-75000"
    parts = re.split(r"\s*[-–—]\s*", cleaned)
    try:
        if len(parts) == 2:
            sal_min = float(parts[0])
            sal_max = float(parts[1])
            return sal_min, sal_max, period
        else:
            numeric = float(parts[0])
            return numeric, numeric, period
    except ValueError:
        return None, None, None


def _parse_location(loc: dict) -> str | None:
    if not loc:
        return None
    addr = loc.get("address", {})
    city = addr.get("addressLocality")
    region = addr.get("addressRegion")
    if city and region:
        return f"{city}, {region}"
    return city or region or None


# The feed almost never fills jobLocation, so read it from the posting. Only
# what the posting says about the position's own office counts: "for her
# Washington, D.C. office", "based in the district office". A passing mention
# ("occasional travel to Washington, D.C.", "coordinate with the district
# office") says nothing about where the job is.
_POSSESSIVE = r"(?:(?:his|her|their|the|our|its)\s+)?(?:(?:Congress\w*|Representative|Rep\.?)['’]s?\s+)?"
_DC_OFFICE_RE = re.compile(
    r"\bWashington,?\s*D\.?\s?C\.?,?\s+(?:office|offices|team|staff|internship)\b"
    # Bare "DC" only before "office": "DC-based events" and "DC staff" are
    # about the office's work, not where this position sits
    r"|\b(?:the|his|her|their|our)\s+D\.?C\.?\s+office\b"
    rf"|\bbased\s+(?:in|out\s+of)\s+{_POSSESSIVE}Washington,?\s*D\.?\s?C\b"
    r"|\bCapitol\s+Hill\s+office\b",
    re.IGNORECASE,
)
_DISTRICT_OFFICE_RE = re.compile(
    rf"\b(?:for|in|join|based\s+(?:in|out\s+of)|work(?:s|ing)?\s+(?:in|at|out\s+of))\s+(?:one\s+of\s+)?{_POSSESSIVE}"
    # An optional "Ontario, California" before it: capitalized place names
    # only, so "in coordination with the district office" doesn't match
    r"(?-i:(?:[A-Z][\w.]*(?:\s+[A-Z][\w.]*){0,2},?\s+(?:[A-Z]{2}|[A-Z][a-z]+(?:\s+[A-Z][a-z]+)?)\s+)?)"
    r"district\s+offices?\b"
    r"|(?:^\s*|\b(?:a|an|is|position|role)\s+)district[\s-]based\b",
    re.IGNORECASE,
)
_DISTRICT_TITLE_RE = re.compile(r"\b(?:district|field|caseworker|case\s*worker|regional)\b", re.IGNORECASE)
# Committee, caucus and leadership staff work in Washington
_DC_EMPLOYER_RE = re.compile(
    r"\b(?:committee|subcommittee|caucus|coalition|conference|task\s+force|leader|whip|speaker)\b",
    re.IGNORECASE,
)
_DISTRICT_CODE_RE = re.compile(r"\b([A-Z]{2})-(?:\d{1,2}|AL)\b")
_STATE_BY_NAME = {name.lower(): code for code, name in STATE_NAMES.items()}
# "Washington" alone is ambiguous with D.C., so it isn't matched by name
_STATE_NAME_RE = re.compile(
    r"\b(" + "|".join(sorted((re.escape(n) for n in STATE_NAMES.values() if n != "Washington"), key=len, reverse=True)) + r")\b"
)


def infer_location(title: str, description: str, org: str) -> str | None:
    """Where the job is, from what the posting says about the position's office.

    A district title ("District Director", "Field Representative") or a
    posting for the member's district office is in the member's state; a
    posting for the Washington, D.C. office, or committee, caucus or
    leadership staff, is in Washington, DC. Anything else stays unknown.
    """
    if _DISTRICT_TITLE_RE.search(title):
        return _state_name(description, org)
    if _DC_OFFICE_RE.search(description):
        return "Washington, DC"
    if _DISTRICT_OFFICE_RE.search(description):
        return _state_name(description, org)
    if _DC_EMPLOYER_RE.search(org):
        return "Washington, DC"
    return None


def _state_name(description: str, org: str) -> str | None:
    state = _member_state(description, org)
    return STATE_NAMES[state] if state else None


def _member_state(description: str, org: str) -> str | None:
    """The hiring member's state: "(NV-02)", the member list, or "Massachusetts
    Democratic Congressman-elect seeks ..." """
    m = _DISTRICT_CODE_RE.search(description)
    if m and m.group(1) in STATE_NAMES:
        return m.group(1)
    member = find_member(org) if org.startswith("Rep.") else None
    if member:
        return member.state
    first_sentence = re.split(r"(?<=[a-z]{3})\.\s", description, maxsplit=1)[0]
    m = _STATE_NAME_RE.search(first_sentence)
    return _STATE_BY_NAME[m.group(1).lower()] if m else None


def _normalize_employment_type(value: str | None) -> str | None:
    if not value:
        return None
    if value == "FULL_TIME":
        return "Full Time"
    return value


def _parse_datetime(value: str | None) -> datetime | None:
    if not value:
        return None
    dt = datetime.fromisoformat(value)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt
