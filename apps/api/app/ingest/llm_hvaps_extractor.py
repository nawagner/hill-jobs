"""Ask Claude Haiku for an HVAPS listing's title and office when the parser can't tell.

The rule-based parser (hvaps_pdf_parser.py) handles the phrasings HVAPS has used
so far. When a new one slips past it, the listing gets "Unknown Position" or the
generic "U.S. House of Representatives". For a *new* listing in that state, this
asks the model, then checks its answer before using it:

- a member must be a sitting member (find_member) or, for a member-elect or
  anyone else, every word of the name must appear in the listing;
- a committee must be a known House or joint committee, written the way the
  parser writes committees ("House Energy and Commerce Committee - Democrats");
- every word of a title must appear in the listing.

Anything that fails a check is dropped, so the parser's answer stands. Uses the
same OpenRouter key as the salary fallback (llm_salary_extractor.py).
"""

import json
import logging
import os
import re
from dataclasses import dataclass

import httpx

from app.data.members import find_member
from app.ingest.hvaps_pdf_parser import (
    GENERIC_ORGANIZATION,
    UNKNOWN_TITLE,
    _known_committee,
)
from app.ingest.llm_salary_extractor import OPENROUTER_URL

logger = logging.getLogger(__name__)

# Meta Muse Ember: on Artificial Analysis (snapshot 2026-11-11) it scores 36.0 on
# the Intelligence Index to Claude Haiku 5.5's 36.5, at the same $0.10 / $0.50 per
# 1M tokens, but uses about a third of the tokens ($0.14 vs $0.41 per index task)
# and answers about twice as fast. No cheaper model on OpenRouter came within
# 3 points of either.
MODEL = "meta/muse-ember"

# The answer, as a JSON schema the model must follow (OpenRouter structured outputs)
RESPONSE_FORMAT = {
    "type": "json_schema",
    "json_schema": {
        "name": "hvaps_listing",
        "strict": True,
        "schema": {
            "type": "object",
            "properties": {
                "title": {"type": ["string", "null"]},
                "office_kind": {
                    "type": "string",
                    "enum": ["member", "member_elect", "committee", "other", "anonymous"],
                },
                "office_name": {"type": ["string", "null"]},
                "party": {"type": ["string", "null"], "enum": ["D", "R", None]},
            },
            "required": ["title", "office_kind", "office_name", "party"],
            "additionalProperties": False,
        },
    },
}

SYSTEM_PROMPT = """\
You read one job listing from the U.S. House Vacancy Announcement and Placement
Service (HVAPS) bulletin. Identify the job title and the office that is hiring.

Return a JSON object with these fields:
- "title": the job title as the listing states it (for example "Legislative
  Director" or "Counsel or Professional Staff Member"), or null if the listing
  never names one.
- "office_kind": one of "member" (a sitting Representative, Delegate or Resident
  Commissioner), "member_elect", "committee" (a House or joint committee's staff,
  including its subcommittees), "other" (a caucus, coalition, leadership office or
  House support office), or "anonymous" (the listing doesn't name the office).
- "office_name": for "member" and "member_elect", the person's full name without
  any title ("Josh Harder"); for "committee", the full committee's name ("Energy
  and Commerce", "Veterans' Affairs", "Joint Committee on Taxation"), not a
  subcommittee; for "other", the office's name as written ("New Democrat
  Coalition"); for "anonymous", null.
- "party": "D" or "R" if the listing says the job is with one party's staff or a
  member of that party, otherwise null.

Use only what the listing says. Don't guess a name the listing doesn't give.
Return ONLY the JSON object, no other text."""

# Words a name or title may contain that needn't appear in the listing verbatim
_IGNORABLE_WORDS = {"rep", "rep.-elect", "of", "the", "and", "on", "for", "a", "an", "committee", "house"}


@dataclass
class HvapsLlmResult:
    title: str | None
    organization: str | None


def extract_title_and_office_with_llm(
    listing_text: str,
    api_key: str | None = None,
) -> HvapsLlmResult | None:
    """Ask the model for the title and office; return only answers that check out."""
    api_key = api_key or os.environ.get("OPENROUTER_API_KEY")
    if not api_key:
        logger.warning("OPENROUTER_API_KEY not set, skipping LLM HVAPS extraction")
        return None

    # The title and office are always in the opening
    text = listing_text[:3000]
    try:
        resp = httpx.post(
            OPENROUTER_URL,
            headers={
                "Authorization": f"Bearer {api_key}",
                "Content-Type": "application/json",
            },
            json={
                "model": MODEL,
                "messages": [
                    {"role": "system", "content": SYSTEM_PROMPT},
                    {"role": "user", "content": text},
                ],
                "response_format": RESPONSE_FORMAT,
                # Reading a title and office off a listing needs little thinking.
                # The limit covers that reasoning plus one short JSON object, so the
                # answer isn't cut off.
                "reasoning": {"effort": "low", "exclude": True},
                "max_tokens": 1000,
            },
            timeout=30,
        )
        resp.raise_for_status()
        content = resp.json()["choices"][0]["message"]["content"].strip()
    except (httpx.HTTPError, KeyError, IndexError, ValueError):
        logger.exception("OpenRouter call for HVAPS title/office failed")
        return None

    if content.startswith("```"):
        content = content.split("\n", 1)[1] if "\n" in content else content[3:]
        content = content.rsplit("```", 1)[0]
    try:
        data = json.loads(content.strip())
    except json.JSONDecodeError:
        logger.warning("Unparseable LLM HVAPS response: %s", content[:200])
        return None
    if not isinstance(data, dict):
        return None

    title = _checked_title(data.get("title"), listing_text)
    organization = _checked_organization(data, listing_text)
    if title is None and organization is None:
        return None
    return HvapsLlmResult(title=title, organization=organization)


def _words(text: str) -> list[str]:
    """Lowercase words, without trailing punctuation or a possessive "'s"."""
    words = re.findall(r"[a-z0-9][a-z0-9'.\-]*", text.lower().replace("’", "'"))
    return [re.sub(r"'s$", "", w.rstrip(".'-")) for w in words]


def _all_words_in(name: str, listing_text: str) -> bool:
    """Every meaningful word of `name` appears in the listing (any order)."""
    listing_words = set(_words(listing_text))
    # Also match the parts of hyphenated or slashed words: "Press/Digital"
    for w in list(listing_words):
        listing_words.update(p for p in re.split(r"[/\-]", w) if p)
    needed = [w.strip(".'") for w in _words(name.replace("/", " ")) if w not in _IGNORABLE_WORDS]
    return bool(needed) and all(w in listing_words for w in needed)


def _checked_title(title: object, listing_text: str) -> str | None:
    if not isinstance(title, str):
        return None
    title = re.sub(r"\s+", " ", title).strip(" .,;:")
    if not 3 <= len(title) <= 100 or title == UNKNOWN_TITLE:
        return None
    return title if _all_words_in(title, listing_text) else None


def _checked_organization(data: dict, listing_text: str) -> str | None:
    kind = data.get("office_kind")
    name = data.get("office_name")
    party = data.get("party")
    if not isinstance(name, str) or not name.strip():
        return None
    name = re.sub(r"\s+", " ", name).strip(" .,;:")

    if kind == "member":
        member = find_member(f"Rep. {name}")
        if member:
            return member.name
        # Not in the member list: only trust a name the listing spells out
        return f"Rep. {name}" if _all_words_in(name, listing_text) else None

    if kind == "member_elect":
        return f"Rep.-elect {name}" if _all_words_in(name, listing_text) else None

    if kind == "committee":
        words = name.replace("&", "and").replace("’", "'").split()
        org = _known_committee(words) or _known_committee(["Joint", *words])
        if org is None:
            return None
        if party in ("D", "R") and not org.startswith("Joint"):
            org += " - Democrats" if party == "D" else " - Republicans"
        return org

    if kind == "other":
        if len(name) <= 80 and _all_words_in(name, listing_text):
            return name
    return None


def needs_llm(title: str, organization: str) -> bool:
    """The parser fell back on the title or the office."""
    return title == UNKNOWN_TITLE or organization == GENERIC_ORGANIZATION
