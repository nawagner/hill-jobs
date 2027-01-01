"""Ask Meta Muse Ember for an HVAPS listing's title and office when the parser can't tell.

The rule-based parser (hvaps_pdf_parser.py) handles the phrasings HVAPS has used
so far. When a new one slips past it, the listing gets "Unknown Position" or the
generic "U.S. House of Representatives". For a *new* listing in that state, this
asks the model, then checks its answer before using it:

- a member must be on the member list (find_member) or, for a member-elect
  who isn't yet or anyone else, every word of the name must appear in the listing;
- a committee must be a known House or joint committee, written the way the
  parser writes committees ("House Energy and Commerce Committee - Democrats");
- every word of a title must appear in the listing.

Anything that fails a check is dropped, so the parser's answer stands. Uses the
same OpenRouter key as the salary fallback (llm_salary_extractor.py), with a
stronger model, since a wrong office can also get a real listing skipped as a
cross-source duplicate.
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

# OpenAI GPT-6.1 Terra at high reasoning effort: 42.4 on Artificial Analysis's
# Intelligence Index (snapshot 2026-11-11) to Muse Ember's 36.0, for about twice
# the cost per index task ($0.26 vs $0.14) at $1 / $5 per 1M tokens. This only
# runs for the few new listings per bulletin the parser can't read: about a cent
# a call. It takes no temperature setting.
MODEL = "openai/gpt-6.1-terra"
REASONING = {"effort": "high", "exclude": True}
MAX_TOKENS = 4000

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
    r"\b(?:serves on|serving on|sits on|sit on|assignments?|members?|"
    r"congressman|congresswoman|congressmember|representative|rep|"
    r"(?:democrat|republican|democratic|republican)s?\s+on)\b"
)

# The hiring sentence: "<office> seeks <title> ...". The model's answer must
# come from it: the office from before the verb, the title from right after it.
_HIRING_VERB_RE = re.compile(
    r"\b(?:(?:is|are)\s+)?(?:"
    r"seek(?:s|ing)?|hiring|recruiting|looking\s+(?:for|to\s+hire)|"
    r"(?:accepting|inviting|invites)\s+applications\s+for|"
    r"(?:has|have)\s+an?\s+(?:immediate\s+|urgent\s+)?(?:need|opening|vacancy)"
    r"(?:\s+(?:for|to\s+(?:hire|fill)))?"
    r")\b",
    re.IGNORECASE,
)
# Sentence ends: a period after a word of 3+ lowercase letters, so "Rep.",
# "D.C." and "C." don't end one
_SENTENCE_END_RE = re.compile(r"(?<=[a-z]{3})[.!?]\s+|;\s+")
# Where the title right after the verb ends: "a Legislative Assistant | to cover ..."
_TITLE_END_RE = re.compile(
    r"\b(?:who|that|which|to|for|with|in|on|at|under|reporting|reports|based|starting|"
    r"beginning|from|located|available)\b|[;:(]",
    re.IGNORECASE,
)
# Words that may come before the office's name in the hiring sentence: "The
# D.C. Office of Congressman", "The Democratic staff of the House Committee on".
# Anything else ("A Member serving under Chairman Jordan", "A Democratic office
# active in the Progressive Caucus") means the name isn't the employer.
_LEAD_IN_WORDS = {
    "the", "a", "an", "office", "offices", "of", "staff", "team", "d", "c", "dc",
    "washington", "district", "u", "s", "us", "house", "joint", "committee", "on",
    "democratic", "republican", "democrats", "republicans", "majority", "minority",
    "full", "congressman", "congresswoman", "congressmember", "rep", "representative",
    "delegate", "resident", "commissioner", "chairman", "chairwoman", "chair",
    "leader", "whip", "speaker", "honorable", "hon", "elect", "incoming",
}

# Offices that are part of a member's office, not an employer of their own
_PART_OF_AN_OFFICE_RE = re.compile(
    r"\b(?:district|personal|washington|d\.?\s?c\.?|state|regional|field|front|main)\s+office\b",
    re.IGNORECASE,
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
    data = request_json(
        SYSTEM_PROMPT,
        text,
        RESPONSE_FORMAT,
        api_key,
        "HVAPS title/office",
        model=MODEL,
        reasoning=REASONING,
        max_tokens=MAX_TOKENS,
        temperature=None,
        timeout=90,
    )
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


def _hiring_sentence(listing_text: str) -> tuple[str, str] | None:
    """(the office part, the title part) of the listing's hiring sentence.

    "The office of Rep. Mike Johnson seeks a Legislative Correspondent to ..."
    gives ("The office of Rep. Mike Johnson", "a Legislative Correspondent").
    Only the first three sentences are read; None if none of them hires.
    """
    lines = listing_text.strip().split("\n", 1)
    if re.fullmatch(r"[A-Z]{2,5}-[\w-]+", lines[0].strip()) and len(lines) > 1:
        listing_text = lines[1]  # the listing's ID line
    text = re.sub(r"\s+", " ", listing_text)[:2000]
    for sentence in _SENTENCE_END_RE.split(text)[:3]:
        m = _HIRING_VERB_RE.search(sentence)
        if m and m.start() > 0:
            rest = re.sub(r"^\s*(?:to\s+(?:hire|fill)\s+)", "", sentence[m.end() :], flags=re.IGNORECASE)
            return _drop_heading(sentence[: m.start()]), _TITLE_END_RE.split(rest[:150], maxsplit=1)[0]
    return None


def _drop_heading(office: str) -> str:
    """Drop a heading run into the sentence: "SUMMARY: Congressman ...",
    "Press Assistant The Energy and Commerce Committee ..." """
    office = office.rsplit(":", 1)[-1]
    m = re.search(r"\b(?:The|An?)\b", office)  # capitalized: where the sentence starts
    if not m or re.search(r"\b(?:serv(?:es|ing)|sits?|members?)\s+(?:on|of)\b", office[: m.start()], re.IGNORECASE):
        # "Senior Republican Member Serving On The Armed Services Committee
        # Seeks ...": a Title Case sentence, not a heading
        return office
    return office[m.start() :]


def _checked_title(title: object, listing_text: str) -> str | None:
    if not isinstance(title, str):
        return None
    title = re.sub(r"\s+", " ", title).strip(" .,;:")
    if not 3 <= len(title) <= 100 or title == UNKNOWN_TITLE:
        return None
    hiring = _hiring_sentence(listing_text)
    if not hiring or not _phrase_in(title, hiring[1]):
        return None
    # The whole title, not part of it: "Chief of Staff" from "a Deputy Chief
    # of Staff" drops the rank. Every capitalized word there must be in it.
    def stems(text: str) -> set[str]:  # "Interns" for "Intern"
        return {w.rstrip("s") for w in _fold_words(text)} - {""}

    capitalized = " ".join(re.findall(r"\b[A-Z][\w’'-]*", hiring[1]))
    return title if stems(capitalized) <= stems(title) else None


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
    hiring = _hiring_sentence(listing_text)
    if hiring is None:
        return None
    office = hiring[0]
    folded_office = " ".join(_fold_words(office))

    if kind == "member_elect" and find_member(f"Rep. {_HONORIFIC_RE.sub('', name)}"):
        # Already on the member list, sworn in or not: the stricter check below
        kind = "member"

    if kind == "member":
        # Only a listed member the listing itself names: many listings don't
        # name the office, and a guessed member would also match that member's
        # Domewatch listing as a duplicate. An incoming member who isn't on the
        # list yet is "member_elect".
        # A committee or caucus hiring under its chair's name is not the
        # member's own office: leave that to the committee check
        if re.search(r"\b(?:committee|subcommittee|caucus|conference)\b", folded_office):
            return None
        # Nor is a leader's or chair's: "The Office of Speaker Mike Johnson",
        # "Whip Steve Scalise", "Chairman Jim Jordan" hire for those offices
        if re.search(r"\b(?:leader|whip|speaker|chair|chairman|chairwoman|ranking)\b", folded_office):
            return None
        member = find_member(f"Rep. {_HONORIFIC_RE.sub('', name)}")
        if member is None or not named_in_text(member, office):
            return None
        canonical = _fold_words(member.name)
        last = canonical[-1]
        # Room for as many given names as the member has: "Joe" for Rep. Joseph
        # D. Morelle, "Mary Gay" for Rep. Mary Gay Scanlon, but not "supporting
        # Jim" in "The office supporting Jim Jordan"
        given = max(1, len([w for w in canonical[1:-1] if len(w) > 1]))
        leads = any(
            _leads_office(m.start(), folded_office, names_before=given)
            for m in re.finditer(rf"\b{re.escape(last)}\b", folded_office)
        )
        return member.name if leads else None

    if kind == "member_elect":
        name = _HONORIFIC_RE.sub("", name)
        # A full name, written as one phrase in the listing, that isn't a place
        if (
            len(_identifying_words(name)) >= 2
            and not _NOT_AN_OFFICE_RE.search(name)
            and _phrase_leads(name, office)
            and _elect_names(name, office)
        ):
            return f"Rep.-elect {name}"
        return None

    if kind == "committee":
        words = name.replace("&", "and").replace("’", "'").split()
        org = _known_committee(words) or _known_committee(["Joint", *words])
        if org is None or not _committee_staff_named(org, office):
            return None
        if not org.startswith("Joint"):
            if party == "D" and re.search(r"\bDemocrat(?:s|ic)?\b", office):
                org += " - Democrats"
            elif party == "R" and re.search(r"\bRepublicans?\b", office):
                org += " - Republicans"
        return org

    if kind == "other":
        # A caucus, coalition, leadership or support office, named as such
        if (
            len(name) <= 80
            and _OTHER_OFFICE_RE.search(name)
            and not _NOT_AN_OFFICE_RE.search(name)
            and not _PART_OF_AN_OFFICE_RE.search(name)
            and not _MEMBER_OFFICE_CONTEXT_RE.search(folded_office)
            and _identifying_words(name)
            and _phrase_leads(name, office)
            and not _describes_an_office(name, folded_office)
        ):
            return name
    return None


def _elect_names(name: str, office: str) -> bool:
    """The office part names this person, capitalized, as a member-elect:
    "Congressman-elect Adrian Boafo", "Incoming Congresswoman Jane Roe",
    "Adrian Boafo (Rep.-elect, MD-04)"."""
    words = [re.escape(w) for w in re.findall(r"[\w’'.-]+", name)]
    if not words or not all(w[:1].isupper() for w in re.findall(r"[\w’'.-]+", name)):
        return False
    proper = r"\s+".join(words)
    elect = r"(?:-?elect\b|incoming\b|newly\s+elected\b)"
    before = rf"{elect}(?:\W+\w+){{0,2}}?\W+{proper}"
    after = rf"{proper}(?:['’]s)?\W+(?:\w+\W+){{0,2}}?{elect}"
    return bool(re.search(before, office, re.IGNORECASE) or re.search(after, office))


def _describes_an_office(name: str, folded_office: str) -> bool:
    """The name describes some office rather than naming one: "A progressive
    office", "A Freedom Caucus office", "The office of Josh Harder"."""
    tokens = _fold_words(name)
    if tokens[-1] == "office":
        return True
    pattern = r"\b" + r"\s+".join(map(re.escape, tokens)) + r"\s+(?:offices?|members?)\b"
    if re.search(pattern, folded_office):
        return True
    m = re.match(r"(?:the\s+)?office\s+of\s+(?:the\s+)?(.+)", " ".join(tokens))
    return bool(m and find_member(f"Rep. {m.group(1)}"))


def _committee_staff_named(org: str, office: str) -> bool:
    """The hiring sentence's office part names this committee's staff.

    The committee's own words must appear together ("Ways and Means"), next to
    "Committee" (or a staff word like "Democrats", for multi-word names), and
    the office part must not describe a member's office ("A Member who serves
    on the Energy and Commerce Committee seeks ...").
    """
    folded = " ".join(_fold_words(office))
    if _MEMBER_OFFICE_CONTEXT_RE.search(folded):
        return False
    core = re.sub(r"^(?:House|Joint)\s+|\s+Committee$", "", org)
    core = re.sub(r"^Committee\s+on\s+(?:the\s+)?", "", core)
    tokens = [t for t in _fold_words(core) if t != "and"]
    if not tokens:
        return False
    phrase = re.compile(r"\b" + r"\s+(?:and\s+)?".join(map(re.escape, tokens)) + r"\b")
    near = {"committee", "committees", "subcommittee"}
    if len(tokens) > 1:
        near |= {"democrats", "republicans", "majority", "minority"}
    for m in phrase.finditer(folded):
        if near & set(folded[max(0, m.start() - 30) : m.end() + 30].split()) and _leads_office(m.start(), folded):
            return True
    return False


def _leads_office(match_start: int, folded_office: str, names_before: int = 0) -> bool:
    """Only lead-in words come before the match (plus up to `names_before`
    other words right before it: a member's first and middle names)."""
    before = folded_office[:match_start].split()
    # Skip back over the given names and initials: "Joe", "Henry C."
    i = len(before)
    while i and (len(before[i - 1]) == 1 or (names_before and before[i - 1] not in _LEAD_IN_WORDS)):
        if len(before[i - 1]) > 1:
            names_before -= 1
        i -= 1
    before = before[:i]
    if "subcommittee" in before:
        # "The Subcommittee on Health of the Energy and Commerce Committee"
        before = before[: before.index("subcommittee")]
    return all(w in _LEAD_IN_WORDS for w in before)


def _phrase_leads(name: str, office: str) -> bool:
    """The name is the office part's subject: in order, after only lead-in words."""
    tokens = _fold_words(name)
    if not tokens:
        return False
    folded = " ".join(_fold_words(office))
    pattern = r"\b" + r"\s+".join(map(re.escape, tokens)) + r"(?:e?s|\s+s)?\b"
    return any(_leads_office(m.start(), folded) for m in re.finditer(pattern, folded))


def _phrase_in(name: str, listing_text: str) -> bool:
    """The name's words appear together, in order, in the text."""
    tokens = _fold_words(name)
    if not tokens:
        return False
    # "Legislative Interns" for "Legislative Intern"; "Boafo's" folds to "boafo s"
    pattern = r"\b" + r"\s+".join(map(re.escape, tokens)) + r"(?:e?s|\s+s)?\b"
    return re.search(pattern, " ".join(_fold_words(listing_text))) is not None


def _fold_words(text: str) -> list[str]:
    text = text.lower().replace("’", "'").replace("&", " and ")
    return re.findall(r"[a-z0-9]+", text)


def needs_llm(title: str, organization: str) -> bool:
    """The parser fell back on the title or the office."""
    return title == UNKNOWN_TITLE or organization == GENERIC_ORGANIZATION
