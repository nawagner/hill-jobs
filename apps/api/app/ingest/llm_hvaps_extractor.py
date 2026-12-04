"""Ask Meta Muse Ember for an HVAPS listing's title and office when the parser can't tell.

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
same OpenRouter key, model and request settings as the salary fallback
(llm_salary_extractor.py).
"""

import logging
import os
import re
from dataclasses import dataclass

from app.data.members import find_member, named_in_text
from app.ingest.hvaps_pdf_parser import (
    _STATES,
    GENERIC_ORGANIZATION,
    UNKNOWN_TITLE,
    _known_committee,
)
from app.ingest.llm_salary_extractor import json_schema_format, request_json

logger = logging.getLogger(__name__)

# The answer, as a JSON schema the model must follow
RESPONSE_FORMAT = json_schema_format(
    "hvaps_listing",
    {
        "type": "object",
        "properties": {
            "title": {"type": ["string", "null"]},
            "office_kind": {
                "type": "string",
                "enum": ["member", "member_elect", "committee", "other", "anonymous"],
            },
            "office_name": {"type": ["string", "null"]},
            "party": {"anyOf": [{"type": "string", "enum": ["D", "R"]}, {"type": "null"}]},
        },
        "required": ["title", "office_kind", "office_name", "party"],
        "additionalProperties": False,
    },
)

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

# Words that don't identify an office by themselves: "Democratic Member",
# "Congress" and "California" name no one
_GENERIC_OFFICE_WORDS = {
    "member", "members", "office", "offices", "congress", "congressional",
    "democrat", "democrats", "democratic", "republican", "republicans",
    "representative", "representatives", "u.s", "us", "united", "states",
    "staff", "team", "majority", "minority", "joint", "subcommittee", "full",
}

# "Representative Josh Harder", "Congresswoman-elect ..."
_HONORIFIC_RE = re.compile(
    r"^(?:(?:rep(?:resentative)?|congress(?:man|woman|member)|del(?:egate)?|resident\s+commissioner)"
    r"\.?(?:-elect)?\s+)+",
    re.IGNORECASE,
)

# A sentence about a member's office or committee assignments, where a
# committee name doesn't make the employer that committee's staff
_MEMBER_OFFICE_CONTEXT_RE = re.compile(
    r"\b(?:serves on|serving on|sits on|sit on|assignments?|members? of|members? on|"
    r"ranking member|congressman|congresswoman|congressmember|representative|rep)\b"
)

# "other" offices: caucuses, coalitions, leadership and House support offices
_OTHER_OFFICE_RE = re.compile(
    r"\b(?:caucus|coalition|task force|conference|office|leader|whip|speaker|clerk|"
    r"chaplain|parliamentarian|officer|sergeant|inspector general|historian|"
    r"commission|counsel|library|police)\b",
    re.IGNORECASE,
)
# ...but not an anonymous member's office ("Democratic Member from California")
_NOT_AN_OFFICE_RE = re.compile(
    rf"\b(?:members?|delegation|congress(?:man|woman|member)|rep|representative|{_STATES})\b",
    re.IGNORECASE,
)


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
    data = request_json(SYSTEM_PROMPT, text, RESPONSE_FORMAT, api_key, "HVAPS title/office")
    if data is None:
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


def _identifying_words(name: str) -> list[str]:
    return [
        w for w in _words(name.replace("/", " "))
        if w not in _IGNORABLE_WORDS and w not in _GENERIC_OFFICE_WORDS
    ]


def _checked_organization(data: dict, listing_text: str) -> str | None:
    kind = data.get("office_kind")
    name = data.get("office_name")
    party = data.get("party")
    if not isinstance(name, str) or not name.strip():
        return None
    name = re.sub(r"\s+", " ", name).strip(" .,;:")

    if kind == "member":
        # Only a sitting member the listing itself names: many listings don't
        # name the office, and a guessed member would also match that member's
        # Domewatch listing as a duplicate. An incoming member is "member_elect".
        member = find_member(f"Rep. {_HONORIFIC_RE.sub('', name)}")
        return member.name if member and named_in_text(member, listing_text) else None

    if kind == "member_elect":
        name = _HONORIFIC_RE.sub("", name)
        # A full name, written as one phrase in the listing, that isn't a place
        if (
            len(_identifying_words(name)) >= 2
            and not _NOT_AN_OFFICE_RE.search(name)
            and _phrase_in(name, listing_text)
        ):
            return f"Rep.-elect {name}"
        return None

    if kind == "committee":
        words = name.replace("&", "and").replace("’", "'").split()
        org = _known_committee(words) or _known_committee(["Joint", *words])
        if org is None or not _committee_staff_named(org, listing_text):
            return None
        if not org.startswith("Joint"):
            if party == "D" and re.search(r"\bDemocrat(?:s|ic)?\b", listing_text):
                org += " - Democrats"
            elif party == "R" and re.search(r"\bRepublicans?\b", listing_text):
                org += " - Republicans"
        return org

    if kind == "other":
        # A caucus, coalition, leadership or support office, named as such
        if (
            len(name) <= 80
            and _OTHER_OFFICE_RE.search(name)
            and not _NOT_AN_OFFICE_RE.search(name)
            and _identifying_words(name)
            and _all_words_in(name, listing_text)
        ):
            return name
    return None


def _committee_staff_named(org: str, listing_text: str) -> bool:
    """The listing names this committee as the employer, not as one a member serves on.

    The committee's own words must appear together ("Ways and Means"), next to
    "Committee" (or a staff word like "Democrats", for multi-word names), in a
    sentence that doesn't describe a member's office or committee assignments.
    """
    core = re.sub(r"^(?:House|Joint)\s+|\s+Committee$|^Committee\s+on\s+(?:the\s+)?", "", org)
    core = re.sub(r"^Committee\s+on\s+(?:the\s+)?", "", core)
    tokens = [t for t in _fold_words(core) if t != "and"]
    if not tokens:
        return False
    phrase = re.compile(r"\b" + r"\s+(?:and\s+)?".join(map(re.escape, tokens)) + r"\b")
    near = {"committee", "committees", "subcommittee"}
    if len(tokens) > 1:
        near |= {"democrats", "republicans", "majority", "minority"}
    for sentence in re.split(r"[.;\n]+", listing_text):
        folded = " ".join(_fold_words(sentence))
        if _MEMBER_OFFICE_CONTEXT_RE.search(folded):
            continue
        for m in phrase.finditer(folded):
            around = folded[max(0, m.start() - 30) : m.end() + 30].split()
            if near & set(around):
                return True
    return False


def _phrase_in(name: str, listing_text: str) -> bool:
    """The name's words appear together, in order, in the listing."""
    tokens = _fold_words(name)
    return bool(tokens) and re.search(
        r"\b" + r"\s+".join(map(re.escape, tokens)) + r"(?:\s+s)?\b", " ".join(_fold_words(listing_text))
    ) is not None


def _fold_words(text: str) -> list[str]:
    text = text.lower().replace("’", "'").replace("&", " and ")
    return re.findall(r"[a-z0-9]+", text)


def needs_llm(title: str, organization: str) -> bool:
    """The parser fell back on the title or the office."""
    return title == UNKNOWN_TITLE or organization == GENERIC_ORGANIZATION
