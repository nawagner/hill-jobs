"""Parse HVAPS (House Vacancy Announcement and Placement Service) PDF bulletins.

Each bulletin contains multiple job listings separated by MEM-XXX-XX identifiers.
"""

import io
import logging
import re

import pdfplumber

from app.data.member_committees import COMMITTEES
from app.data.organizations import _committee_words

logger = logging.getLogger(__name__)

# What a listing gets when the parser can't find its title or office. New
# listings in either state go to the LLM fallback (llm_hvaps_extractor.py).
UNKNOWN_TITLE = "Unknown Position"
GENERIC_ORGANIZATION = "U.S. House of Representatives"

_MEM_ID_PATTERN = re.compile(r"MEM-\d{3}-\d{2}", re.IGNORECASE)
_LOCATION_PATTERN = re.compile(
    r"Location:\s*(.+?)(?:\n|$)", re.IGNORECASE
)
_SALARY_RANGE_PATTERN = re.compile(
    r"Salary\s*(?:Range)?\s*:\s*(.+?)(?:\n|$)", re.IGNORECASE
)

# Patterns to identify the member/office from the introductory sentence
_NAME_END = r"\s*(?:\(|,\s*representing\b|seeks|is\s+(?:seeking|hiring|accepting|now\s+accepting)|has\s|provides\s|offers\s)"
# "Congresswoman", "Congressman-elect", "Congresswoman-Elect"
_CONGRESS_TITLE = r"Congress(?:woman|man)(?:-elect)?"
_MEMBER_PATTERNS = [
    # "The Office of Congresswoman Jane Doe (CA-10) seeks..."
    re.compile(
        rf"(?:The\s+)?Office\s+of\s+({_CONGRESS_TITLE}\s+.+?){_NAME_END}",
        re.IGNORECASE,
    ),
    # "Congresswoman Jane Doe (CA-10) seeks..." or "Congressman-elect ..."
    re.compile(
        rf"({_CONGRESS_TITLE}\s+[\w.\-' ]+?){_NAME_END}",
        re.IGNORECASE,
    ),
    # "The Office of Representative Jane Doe (CA-10)..."
    re.compile(
        rf"(?:The\s+)?Office\s+of\s+(Representative\s+.+?){_NAME_END}",
        re.IGNORECASE,
    ),
    # "The Office of U.S. Representative Jane Doe (CA-10)..."
    re.compile(
        rf"(?:The\s+)?Office\s+of\s+U\.?S\.?\s+(Representative\s+.+?){_NAME_END}",
        re.IGNORECASE,
    ),
    # "Rep. Jane Doe (CA-10) seeks..." or "Rep. Jane Doe's office..."
    re.compile(
        rf"(Rep\.\s+[\w.\-' ]+?){_NAME_END}",
        re.IGNORECASE,
    ),
    # Possessive: "Rep. Angie Craig's office..." or "Congressman John Doe's office..."
    # Note: PDFs may use smart apostrophe (U+2019) or straight apostrophe
    re.compile(
        r"((?:Rep\.|Congress(?:woman|man)|Representative)\s+[\w.\-' ]+?)['\u2019]s\s+(?:office|D\.C\.|district)",
        re.IGNORECASE,
    ),
    # "The Office of Representative Jane Doe, NY-25" (comma + district)
    # or "Office of the Representative Joseph D. Morelle Rochester, NY"
    # Use district pattern (XX-NN) after comma for clean extraction
    re.compile(
        r"(?:The\s+)?Office\s+of\s+(?:the\s+)?(?:U\.?S\.?\s+)?(Representative\s+[\w.\-' ]+?)\s*,\s*[A-Z]{2}-\d+",
        re.IGNORECASE,
    ),
    # "Representative Pat Harrigan (NC-10) seeks...", "Representative-elect Eric Jones (CA-04)"
    re.compile(
        r"\b(Representative(?:-elect)?[ \t]+[A-Z][\w.'\-]*(?:[ \t]+[A-Z][\w.'\-]*){0,3})[ \t]*\(",
    ),
    # "Representative Raul Ruiz, M.D. is a Senior Member of ..."
    re.compile(
        r"\b(Representative[ \t]+[A-Z][\w'\-]*(?:[ \t]+[A-Z][\w.'\-]*){0,3}?)(?:,[ \t]*M\.D\.)?[ \t]+is[ \t]+an?\b",
    ),
    # "Resident Commissioner Pablo José Hernández seeks..."
    re.compile(r"\b(Resident[ \t]+Commissioner[ \t]+[A-Z][\w.'\- \t]+?)[ \t]+(?:seeks|is)\b"),
    # "Office of the Democratic Leader (NY-08)", "Office of the Republican Whip"
    re.compile(
        r"\b(Office\s+of\s+the\s+(?:Democratic|Republican|Majority|Minority)\s+"
        r"(?:Leader|Whip|Caucus\s+Chair(?:wo)?man))\b"
    ),
    # House support offices: "The Office of the Legislative Counsel of the U.S. House ..."
    re.compile(
        r"\b(Office\s+of\s+(?:the\s+)?(?:Legislative\s+Counsel|Law\s+Revision\s+Counsel|"
        r"General\s+Counsel|Inspector\s+General|Parliamentarian|Historian|Chief\s+Administrative\s+Officer|"
        r"Sergeant\s+at\s+Arms|Clerk))\b"
    ),
]

# Committee staff: "The House Committee on Transportation & Infrastructure Democratic
# staff are seeking", "The Committee on Oversight and Government Reform, Democratic
# staff, seeks", "House Judiciary Committee Democratic Staff seeks", "The Joint
# Committee on Taxation". Case-sensitive, so "Subcommittee on ..." doesn't match.
# Name words: capitalized words, "and"/"&"/"of"/"the", and commas inside a name
# ("Science, Space, and Technology").
_CMTE_WORD = r"(?:[A-Z][\w'\u2019]*|and|&|of|the)"
_CMTE_NAME = rf"[A-Z][\w'\u2019]*(?:,?\s+{_CMTE_WORD})*"
_COMMITTEE_ON_RE = re.compile(
    rf"\b(?:(House|Joint)\s+)?(?:Permanent\s+)?(?:Select\s+)?Committee\s+on\s+(?:the\s+)?({_CMTE_NAME})"
)
# A capitalized name word that isn't an article, a staff label or ALL CAPS heading text
_NAME_WORD = (
    r"(?!(?:The|A|An|Staff|Director|Democratic|Republican|Ranking|Member)\b)"
    r"(?![A-Z]{2,}\b)[A-Z][\w'\u2019]*"
)
_NAME_COMMITTEE_RE = re.compile(
    rf"\b(?:(House|Joint)\s+)?({_NAME_WORD}(?:,?\s+(?:{_NAME_WORD}|and|&))*?)\s+Committee\b"
)
# Words that end a committee name: party staff labels and what follows the name
_CMTE_TRAILING_RE = re.compile(
    r"(?:,?\s+(?:and|&|of|the|Democratic|Republican|Democrats|Republicans|Majority|Minority|"
    r"Staff|Director|Subcommittee|Ranking|Member|Chair(?:wo)?man|Chair|Seeks?|Is|Has|"
    r"Are|Committee|House|\([A-Z]+\)))+$"
)
# Words that can't start a committee name ("The Democratic Staff Director of the House ...")
_CMTE_BAD_START = {"The", "Democratic", "Republican", "Staff", "Director", "Ranking", "Member", "Full"}
# Caucuses and coalitions: "The New Democrat Coalition is hiring ..."
_CAUCUS_RE = re.compile(
    r"\b((?:(?!The\b)[A-Z][A-Za-z'\u2019-]*\s+){1,5}(?:Caucus|Coalition))\b"
)
# Anonymous offices that still say where and which party:
# "Massachusetts Democratic Congressman-elect seeks ..."
_STATES = (
    "Alabama|Alaska|Arizona|Arkansas|California|Colorado|Connecticut|Delaware|Florida|Georgia|"
    "Hawaii|Idaho|Illinois|Indiana|Iowa|Kansas|Kentucky|Louisiana|Maine|Maryland|Massachusetts|"
    "Michigan|Minnesota|Mississippi|Missouri|Montana|Nebraska|Nevada|New Hampshire|New Jersey|"
    "New Mexico|New York|North Carolina|North Dakota|Ohio|Oklahoma|Oregon|Pennsylvania|"
    "Rhode Island|South Carolina|South Dakota|Tennessee|Texas|Utah|Vermont|Virginia|"
    "Washington|West Virginia|Wisconsin|Wyoming|Puerto Rico|Guam"
)
_ANONYMOUS_MEMBER_RE = re.compile(
    rf"\b((?:(?:Northern|Southern|Eastern|Western|Central|Upstate|Downstate)\s+)?(?:{_STATES})\s+"
    r"(?:(?:Democratic|Republican)\s+(?:Congress(?:wo)?man|Member)(?:-elect)?|Democrat|Republican))\s+(?:seeks|is)\b"
)
_MEMBER_OF_COMMITTEE_RE = re.compile(
    r"(?:serv(?:ing|es)\s+on|[Mm]ember\s+of|sits\s+on)\s+(?:the\s+)?$"
)
_DEMOCRATIC_STAFF_RE = re.compile(r"\bDemocrat(?:s|ic)\b")
_REPUBLICAN_STAFF_RE = re.compile(r"\bRepublicans?\b")


def parse_hvaps_pdf(pdf_bytes: bytes) -> list[dict]:
    """Parse an HVAPS PDF bulletin into individual job listing dicts.

    Returns a list of dicts with keys:
        source_job_id, title, organization, location, salary_text,
        description_text
    """
    text = _extract_text(pdf_bytes)
    chunks = _split_into_listings(text)
    jobs = []
    for chunk in chunks:
        try:
            job = _parse_listing(chunk)
            if job:
                jobs.append(job)
        except Exception:
            logger.exception("Failed to parse HVAPS listing chunk")
    logger.info("Parsed %d job listings from HVAPS PDF", len(jobs))
    return jobs


def _extract_text(pdf_bytes: bytes) -> str:
    """Extract all text from a PDF."""
    pages = []
    with pdfplumber.open(io.BytesIO(pdf_bytes)) as pdf:
        for page in pdf.pages:
            page_text = page.extract_text()
            if page_text:
                pages.append(page_text)
    return "\n".join(pages)


def _split_into_listings(text: str) -> list[str]:
    """Split the full PDF text into individual listing chunks by MEM-XXX-XX IDs."""
    # Find all MEM ID positions
    matches = list(_MEM_ID_PATTERN.finditer(text))
    if not matches:
        return []

    chunks = []
    for i, match in enumerate(matches):
        start = match.start()
        end = matches[i + 1].start() if i + 1 < len(matches) else len(text)
        chunk = text[start:end].strip()
        if chunk:
            chunks.append(chunk)
    return chunks


def _parse_listing(chunk: str) -> dict | None:
    """Parse a single listing chunk into a structured dict."""
    # Extract MEM ID
    mem_match = _MEM_ID_PATTERN.match(chunk)
    if not mem_match:
        return None
    source_job_id = mem_match.group(0).upper()

    # Extract organization (member/office name)
    organization = _extract_organization(chunk)

    # Extract title — try heading line first, then sentence patterns, then fallback
    title = _extract_title_from_heading(chunk)
    if not title:
        title = _extract_title(chunk)
    if not title:
        title = _extract_title_from_lines(chunk, source_job_id)

    # Committees post one title for several subcommittees; tell them apart
    if title and organization and "Committee" in organization:
        title = _add_subcommittee(title, chunk)

    # Extract location
    location = _extract_location(chunk)

    # Extract salary text (raw, will be parsed by salary_parser later)
    salary_text = _extract_salary_text(chunk)

    return {
        "source_job_id": source_job_id,
        "title": title or UNKNOWN_TITLE,
        "organization": organization or GENERIC_ORGANIZATION,
        "location": location or "Washington, DC",
        "salary_text": salary_text,
        "description_text": chunk,
    }


_SUBCOMMITTEE_ON_RE = re.compile(rf"\bSubcommittee\s+on\s+(?:the\s+)?({_CMTE_NAME})")
_NAME_SUBCOMMITTEE_RE = re.compile(rf"\bthe\s+({_NAME_WORD}(?:,?\s+(?:{_NAME_WORD}|and|&))*?)\s+Subcommittee\b")


def _add_subcommittee(title: str, chunk: str) -> str:
    """ "Counsel or Professional Staff Member" → "Counsel or Professional Staff
    Member, Aviation Subcommittee" when the opening names a subcommittee.

    Committees post the same title for several subcommittees at once; without
    this they read as duplicates.
    """
    text = _join_lines(chunk[:800].split("\n")[:8])
    m = _SUBCOMMITTEE_ON_RE.search(text) or _NAME_SUBCOMMITTEE_RE.search(text)
    if not m:
        return title
    name = _CMTE_TRAILING_RE.sub("", m.group(1)).strip(" ,")
    name = name.replace("\u2019", "'")
    if not name or name.lower() in title.lower():
        return title
    with_sub = f"{title}, {name} Subcommittee"
    return with_sub if len(with_sub) <= 100 else title


def _extract_organization(chunk: str) -> str | None:
    """Extract the member, committee or other office that posted the listing."""
    for pattern in _MEMBER_PATTERNS:
        m = pattern.search(chunk)
        if m:
            return _normalize_org_name(m.group(1).strip())
    # Committee names wrap across PDF lines; only the opening matters
    text = _join_lines(chunk[:1500].split("\n")[:12])
    return _extract_committee(text) or _extract_caucus(text) or _extract_anonymous_member(text)


def _committee_display_name(name: str) -> str:
    """Resume-bank style: "House Committee on the Judiciary" → "House Judiciary Committee"."""
    m = re.fullmatch(r"House Committee on (?:the )?(.+)", name)
    if not m:
        return name  # joint and select committees keep their full names
    if m.group(1) == "House Administration":
        return "Committee on House Administration"
    return f"House {m.group(1)} Committee"


# House and joint committees by the words that identify them (as the Committee
# filter matches them), so "Veterans' Affairs Law Clerk" resolves to Veterans' Affairs
_KNOWN_COMMITTEES = {
    _committee_words(meta["name"]): _committee_display_name(meta["name"])
    for meta in COMMITTEES.values()
    if meta["parent"] is None and meta["chamber"] in ("house", "joint")
}

# "the Transportation and Infrastructure Subcommittee on Aviation": the parent committee
_NAME_SUBCOMMITTEE_ON_RE = re.compile(
    rf"\b(?:(House|Joint)\s+)?({_NAME_WORD}(?:,?\s+(?:{_NAME_WORD}|and|&))*?)\s+Subcommittee\s+on\b"
)


def _known_committee(words: list[str]) -> str | None:
    """The longest leading run of words that names a known committee."""
    for end in range(len(words), 0, -1):
        found = _KNOWN_COMMITTEES.get(_committee_words(" ".join(words[:end])))
        if found:
            return found
    return None


def _extract_committee(text: str) -> str | None:
    """ "The Committee on Energy and Commerce Democratic staff seeks ..." →
    "House Energy and Commerce Committee - Democrats".

    Names follow the House Democrats' resume bank ("House Energy and Commerce
    Committee"), so cross-source dedup and the Committee filter both match. The
    party suffix follows Senate committee staff ("Finance - Democrats") and feeds
    the Party filter. HVAPS posts nothing for Senate committees.
    """
    opening = text[:400]
    fallback = None
    fallback_window = ""
    for regex in (_COMMITTEE_ON_RE, _NAME_COMMITTEE_RE, _NAME_SUBCOMMITTEE_ON_RE):
        for m in regex.finditer(opening):
            # "A senior Republican member serving on the House Financial Services
            # Committee": a member's office, not the committee's staff
            if _MEMBER_OF_COMMITTEE_RE.search(opening[max(0, m.start() - 40) : m.start()]):
                continue
            chamber = m.group(1)
            words = m.group(2).replace("\u2019", "'").split()
            # Party labels sit right beside the name: "The Democratic staff of the
            # House Committee on ...", "... Technology Democrats seek ..."
            window = opening[max(0, m.start() - 40) : m.end() + 40]
            org = _known_committee(words)
            if org is None and chamber == "Joint":
                org = _known_committee(["Joint", *words])
            if org:
                break
            # Not a committee we know: clean up the words as a fallback name
            words = _CMTE_TRAILING_RE.sub("", " ".join(words)).strip(" ,").split()
            while words and words[0] in _CMTE_BAD_START:
                words.pop(0)
            if words and words[0] in {"House", "Joint"}:
                chamber = chamber or words.pop(0)
            if words and fallback is None:
                name = " ".join(words).replace("&", "and")
                fallback = f"Joint Committee on {name}" if chamber == "Joint" else f"House {name} Committee"
                fallback_window = window
        else:
            continue
        break
    else:
        org = fallback
        window = fallback_window if fallback else ""
    if not org:
        return None
    if not org.startswith("Joint"):
        # Beside the name first; otherwise the opening, if it names one party only
        # ("negotiation ... with Republican staff" in a Democratic posting)
        for scope in (window, opening):
            dem = bool(_DEMOCRATIC_STAFF_RE.search(scope))
            rep = bool(_REPUBLICAN_STAFF_RE.search(scope))
            if dem != rep:
                org += " - Democrats" if dem else " - Republicans"
                break
    return org


def _extract_caucus(text: str) -> str | None:
    m = _CAUCUS_RE.search(text[:300])
    if not m:
        return None
    words = m.group(1).split()
    while words and words[0] in {"The", "A", "An"}:
        words.pop(0)
    return " ".join(words) or None


def _extract_anonymous_member(text: str) -> str | None:
    m = _ANONYMOUS_MEMBER_RE.search(text[:300])
    return m.group(1) if m else None


def _normalize_org_name(name: str) -> str:
    """Normalize organization names to align with Domewatch format.

    Converts "Congresswoman Jane Doe" / "Congressman John Doe" to "Rep. Jane Doe".
    """
    m = re.match(r"(?:Congress(?:wo)?man|Representative)(-elect)?\s+(.+)$", name, re.IGNORECASE)
    if m:
        # Members-elect follow the resume bank's "Rep.-elect Mike McGuire"
        return f"Rep.-elect {m.group(2)}" if m.group(1) else f"Rep. {m.group(2)}"
    return name


# --- Title extraction ---
#
# Titles come from three places, tried in order: a heading line right after
# the MEM ID, a phrase in the opening prose ("seeks a Staff Assistant"), or
# failing those, the first title-like line near the top.

_TITLE_LABEL_RE = re.compile(r"^title\s*:\s*(.+)$", re.IGNORECASE)
# " – ", " - ", ", " or " (" between a title and what follows it
_SEPARATOR_RE = re.compile(r"\s+[–—-]\s+|,\s+|\s+\(")
_DASH_RE = re.compile(r"\s+[–—-]\s+")
_COMMITTEE_HEADING_RE = re.compile(
    r"^(?:the\s+)?(?:house\s+|joint\s+)?(?:permanent\s+)?(?:select\s+)?committee\s+on\s+[^–—:]+$",
    re.IGNORECASE,
)
_ORG_HEADING_RE = re.compile(r"\b(?:Committee|Caucus|Coalition|Staff|Office\s+of)\b")
_POSTING_LABEL_RE = re.compile(r"\s(?:job\s+)?(?:posting|announcement)$", re.IGNORECASE)

# Pattern for standalone heading lines: "Title – Member Name (XX-00)" or just "Title"
# These appear on line 2 right after the MEM ID
_HEADING_TITLE_PATTERN = re.compile(
    r"^(.+?)\s*(?:–|—|-)\s*(?:Rep\.|Congresswo?man|U\.S\.\s)", re.IGNORECASE
)

# "POSITION OPENING: DISTRICT DIRECTOR", "JOB POSTING: ..." → keep what follows
_HEADING_PREFIX_RE = re.compile(
    r"^(?:position\s+opening|job\s+(?:posting|opening|announcement|title)|"
    r"now\s+hiring|position|vacancy)\s*:\s*",
    re.IGNORECASE,
)

# Section headers that sometimes sit where a title would ("SUMMARY:",
# "POSITION OVERVIEW", "Requirements:", "Internship Responsibilities")
_HEADER_WORDS = {
    "about", "the", "office", "position", "job", "role", "opening", "posting",
    "announcement", "vacancy", "overview", "summary", "description", "details",
    "requirements", "responsibilities", "qualifications", "duties", "how", "to",
    "apply",
}
_HEADER_LAST_WORDS = {
    "overview", "summary", "description", "requirements", "responsibilities",
    "qualifications", "duties", "benefits", "compensation", "salary", "location",
    "skills", "apply", "instructions", "notice", "eligibility",
}

# Lowercase words allowed inside a Title Case heading
_SMALL_WORDS = {"a", "an", "and", "or", "of", "for", "the", "to", "in", "on", "at", "with"}
# Kept uppercase when title-casing an ALL CAPS heading
_ACRONYMS = {"DC", "HR", "IT", "US", "USA"}
# Words that may join the parts of a title: "Chief of Staff", "Assistant/Secretary"
_CONNECTORS = {"and", "or", "of", "&", "+", "|", "/", "-", "–"}

# Office or member names, which aren't titles: "Office of Rep. ...", "Representative Nancy Mace"
_ORG_RE = re.compile(
    r"\b(?:Congress(?:wo)?man\b|Office\s+of\b|Rep\.|Representative\s+[A-Z][a-z]|Senator\b)"
)

# Job nouns that HVAPS listings often write in lowercase ("seeks press intern",
# "accepting applications for internships", "seeking a fellow")
_LOWERCASE_ROLE_RE = re.compile(
    r"(?:intern|internship|fellow|fellowship|clerk|counsel|professional)s?", re.IGNORECASE
)
_INTERN_RE = re.compile(r"\bintern", re.IGNORECASE)
# Job nouns for the low-confidence "The <Title> serves/will ..." pattern
_ROLE_NOUN_RE = re.compile(
    r"\b(?:intern|internship|fellow|fellowship|clerk|aide|assistant|scheduler|"
    r"caseworker|correspondent|secretary|director|manager|counsel|staffer|"
    r"coordinator|analyst|advis[eo]r|representative|specialist|paralegal|writer|"
    r"chief|officer|associate|administrator|liaison|editor|producer|strategist|"
    r"economist|attorney|investigator|designer)s?\b",
    re.IGNORECASE,
)

# Internship terms: "Spring 2027", "Fall of 2026", "2026 Fall term", "fall intern 2026"
_SEASON = r"(spring|summer|fall|autumn|winter)"
_LEADING_TERM_RE = re.compile(
    rf"(?:{_SEASON}(?:\s+(?:of\s+)?(20\d{{2}}))?|(20\d{{2}})\s+{_SEASON})"
    r"(?:\s+(?:semester|term|session))?(?:\s+|$)",
    re.IGNORECASE,
)
_TERM_RE = re.compile(
    rf"\b(?:{_SEASON}\s+(?:\w+\s+)?(20\d{{2}})|(20\d{{2}})\s+{_SEASON})\b",
    re.IGNORECASE,
)
_HAS_TERM_RE = re.compile(r"\b(?:spring|summer|fall|autumn|winter|20\d{2})\b", re.IGNORECASE)

_LEADING_ARTICLE_RE = re.compile(r"^(?:a|an|the|our|his|her|their)\s+", re.IGNORECASE)
_TRAILING_NOUN_RE = re.compile(
    r"\s+(?:position|role|opportunit(?:y|ies)|program|opening)s?$", re.IGNORECASE
)

# Where a phrase captured by _TITLE_PATTERNS ends: "Staff Assistant to join...",
# "...for her Durham office", "...who can...", end of sentence (but not "D.C. ").
_END = (
    r"(?:\s+(?:to|for|in|who|with|that|during|at|based|starting|beginning)\s"
    r"|(?<!\b[A-Z])\.\s|[;:]|\s*$)"
)

# Sentence patterns, most reliable first. Each entry is (pattern, needs_role_noun).
# Every match is checked by _clean_title_candidate, so a pattern that grabs a
# fragment ("the role of a communications team") falls through to the next match.
_TITLE_PATTERNS = [
    # "... to serve as a Digital Manager ...", "... to join as a fall intern 2026."
    (re.compile(rf"\bto\s+(?:serve|join)\s+as\s+(?:(?:a|an|the)\s+)?(.+?){_END}", re.I), False),
    # "... a highly motivated professional to join its staff as a Legal Research Analyst"
    (re.compile(rf"\bstaff\s+as\s+(?:a|an)\s+([A-Z].+?){_END}"), False),
    # "... to fill the Chief of Staff role ..."
    (re.compile(r"\bfill\s+the\s+(.+?)\s+(?:role|position)", re.I), False),
    # "... to hire a Chief of Staff ..."
    (re.compile(rf"\bto\s+hire\s+(?:a|an)\s+(.+?){_END}", re.I), False),
    # "... candidates for the position of Executive Assistant and Scheduler in ..."
    (re.compile(rf"\b(?:position|role)\s+of\s+(?:(?:a|an|the)\s+)?(.+?){_END}", re.I), False),
    # "... has an immediate opening for an Operations Assistant ...",
    # "We are looking for a District Director who ..."
    (re.compile(rf"\b(?:opening|looking)\s+for\s+(?:a|an)\s+(.+?){_END}", re.I), False),
    # "... seeks an organized Staff Assistant ...", "... seeks press intern ...",
    # "... Committee Seeks Legislative/Financial Services Fellow.", "Democrats seek interns"
    (re.compile(rf"\bseeks?\s+(?:(?:a|an)\s+)?(.+?){_END}", re.I), False),
    # "... is hiring a Legislative Assistant ..."
    (re.compile(rf"\bhiring\s+(?:a|an)\s+(.+?){_END}", re.I), False),
    # "... is seeking a Press Secretary ...", "... is seeking interns for ..."
    (re.compile(rf"\bseeking\s+(?:(?:a|an)\s+)?(.+?){_END}", re.I), False),
    # "... is accepting applications for Fall 2026 paid internships in our ..."
    # "... is currently accepting applicants for a paid Fall Legislative Internship ..."
    (re.compile(rf"\baccepting\s+applica(?:tions|nts)\s+for\s+(.+?){_END}", re.I), False),
    # "The Office of Rep. Josh Harder offers paid internships in our Washington office."
    (re.compile(rf"\boffers\s+(.+?){_END}", re.I), False),
    # "... seeks highly motivated candidates for a paid Spring 2027 internship position ...",
    # "... seeks dedicated candidates for Spring 2027 internship positions in ..."
    (re.compile(r"\bfor\s+(?:(?:a|an)\s+)?([^.;:]{3,60}?)\s+(?:position|role|opening)s?\b", re.I), False),
    # "... seeks candidates for an open Agriculture and Environment Legislative Assistant to ..."
    (re.compile(rf"\bcandidates\s+for\s+(?:(?:a|an|the)\s+)?(.+?){_END}", re.I), False),
    # "The Legislative Director serves as ...", "... the Law Clerk will support ...",
    # "A Paralegal for HOLC assists ..." (case-sensitive: the title must be capitalized)
    (
        re.compile(
            r"\b(?:[Tt]he|An?)\s+((?:[A-Z][\w'’/&+-]*\s+(?:(?:and|of|or|&)\s+)?){0,5}[A-Z][\w'’/&+-]*)"
            r"(?:\s+for\s+(?:the\s+)?[A-Z][\w.]*)?"
            r"\s+(?:serves|supports|assists|manages|reports|works|provides|will|is\s+responsible)\b"
        ),
        True,
    ),
    # "... provides seasonal internship opportunities ..."
    (re.compile(r"\bprovides\s+(.+?internship\s+opportunit\w*)", re.I), False),
    # "Summer internships in Rep. Name's office..." (title at start of listing)
    (re.compile(r"^MEM-\d{3}-\d{2}\s+(.+?internship\w*)\s+in\s", re.I), False),
    # "In the Washington, D.C. office, internships run throughout the year..."
    (re.compile(r"\b(internship\w*)\s+(?:run|program|opportunit)", re.I), False),
]


def _extract_title_from_heading(chunk: str) -> str | None:
    """Extract title from a standalone heading line right after the MEM ID.

    Many HVAPS listings have the format:
        MEM-068-26
        Digital Director | Press Secretary - Congresswoman Nanette Barragán (CA-44)
    or:
        MEM-039-26
        Moderate House Democrat - Legislative Director
    or:
        MEM-216-26
        POSITION OPENING: DISTRICT DIRECTOR
    Section headers in that spot ("SUMMARY:", "POSITION OVERVIEW") are skipped.
    """
    lines = chunk.split("\n")
    if len(lines) < 2:
        return None

    # "TITLE: Professional Staff Member, Subcommittee on Health, House Committee ..."
    for line in lines[1:5]:
        m = _TITLE_LABEL_RE.match(line.strip())
        if m:
            title = _SEPARATOR_RE.split(m.group(1).strip(), maxsplit=1)[0].strip(" ,;:")
            if 3 <= len(title) <= 100:
                return _fix_all_caps(title)

    line2 = lines[1].strip()

    # A committee's name standing alone where a title would be:
    # "HOUSE COMMITTEE ON VETERANS’ AFFAIRS"
    if _COMMITTEE_HEADING_RE.match(line2):
        return None

    # "House Judiciary Committee Democratic Staff – Counsel/Professional Staff Member"
    parts = _DASH_RE.split(line2, maxsplit=1)
    if len(parts) == 2 and _ORG_HEADING_RE.search(parts[0]) and not _ORG_HEADING_RE.search(parts[1]):
        title = parts[1].strip(" ,;:|")
        if 3 <= len(title) <= 80 and _looks_like_title_line(title):
            return _fix_all_caps(title)

    # "CMT Counsel Posting": a label for the posting, not the title; the prose
    # ("seeks a Counsel to join ...") names it better
    if _POSTING_LABEL_RE.search(line2):
        return None

    # Skip lines that start with a member/office intro (these embed the title
    # in prose, handled by _extract_title instead)
    if re.match(
        r"(?:The\s+)?(?:Office\s+of\s+)?(?:Congress(?:wo)?man|Rep(?:resentative)?\.?\s|United\s+States)",
        line2,
        re.IGNORECASE,
    ):
        return None

    # "Internship Opportunity: Office of ..." — extract "Internship Opportunity" as title
    m_intern_heading = re.match(r"(Internship\s+Opportunity)\s*:", line2, re.IGNORECASE)
    if m_intern_heading:
        return m_intern_heading.group(1)

    line2 = _HEADING_PREFIX_RE.sub("", line2)

    # Skip lines that are long prose descriptions (internship intros etc.)
    if len(line2) > 80:
        return None

    # Format: "Title – Member Name (XX-00)" or "Title - Rep. Name (XX-00)"
    m = _HEADING_TITLE_PATTERN.match(line2)
    if m:
        title = m.group(1).strip().rstrip(".,;:|")
        if 3 <= len(title) <= 100:
            return _fix_all_caps(title)

    # Format: short standalone title line (no member name, e.g., "Digital Manager + Press Secretary")
    # Must be relatively short and not look like a sentence or a section header
    if (
        3 <= len(line2) <= 60
        and not line2.endswith((".", ";"))
        and not re.search(r"\b(?:seeks|hiring|seeking)\b", line2, re.IGNORECASE)
        and _looks_like_title_line(line2)
    ):
        return _fix_all_caps(line2)

    return None


def _extract_title(chunk: str) -> str | None:
    """Try to extract the job title from the listing's opening prose."""
    # Join the first lines so titles that wrap across lines still match
    text = _join_lines(chunk[:1500].split("\n")[:15])[:1000]
    for pattern, needs_role_noun in _TITLE_PATTERNS:
        for m in pattern.finditer(text):
            title = _clean_title_candidate(m.group(1), text)
            if title and (not needs_role_noun or _ROLE_NOUN_RE.search(title)):
                return title
    return None


def _join_lines(lines: list[str]) -> str:
    """Join PDF lines with spaces, re-joining words hyphenated across a line break."""
    text = ""
    for line in lines:
        line = line.strip()
        if not line:
            continue
        if re.search(r"[A-Za-z]-$", text):  # "service-" + "oriented"
            text += line
        else:
            text = f"{text} {line}" if text else line
    return text


def _clean_title_candidate(phrase: str, text: str) -> str | None:
    """Turn a phrase captured after "seeks a", "position of", etc. into a title.

    Returns None when the phrase isn't a title ("highly motivated candidates",
    "communications team", "the first point of contact").
    """
    phrase = " ".join(phrase.split())
    phrase = re.sub(r"\s+(?:who|that|which)\s.*$", "", phrase, flags=re.IGNORECASE)
    phrase = phrase.strip(" .,;:")

    # Peel off leading articles, adjectives and the internship term:
    # "a paid Spring 2027 internship" → "internship" (term "Spring 2027")
    term = None
    while True:
        before = phrase
        phrase = _LEADING_ARTICLE_RE.sub("", phrase)
        phrase = _strip_leading_qualifiers(phrase)
        m = _LEADING_TERM_RE.match(phrase)
        if m:
            term = term or _format_term(m)
            phrase = phrase[m.end():]
        if phrase == before:
            break
    phrase = re.sub(r"\s+20\d{2}$", "", phrase)  # "fall intern 2026"
    phrase = _TRAILING_NOUN_RE.sub("", phrase)  # "internship opportunity", "... position"

    words = phrase.split()
    first_cap = next((i for i, w in enumerate(words) if w[:1].isupper()), len(words))
    # A lowercase job noun before any capitalized word is the title
    # ("interns serving the House ..."); otherwise take the capitalized run
    # ("organized Staff Assistant to join", "Operations Assistant help manage").
    lower_roles = [
        i
        for i, w in enumerate(words[:first_cap])
        # "professional staff members": "members" is a role only after "staff"
        if (_is_lowercase_role(w) and (i or not w.lower().startswith("professional")))
        or (i and re.fullmatch(r"members?", w) and words[i - 1] == "staff")
    ]
    if lower_roles:
        role_words = words[: lower_roles[-1] + 1]
        title = _title_case(" ".join(role_words)) if len(role_words) <= 6 else None
    else:
        title = _capitalized_run(words[first_cap:])
    if not title or not _is_plausible_title(title):
        return None

    # Internship titles carry their term: "Fall 2026 Legislative Interns"
    if _INTERN_RE.search(title) and not (term and term[-1].isdigit()):
        m = _TERM_RE.search(text[:600])
        if m:
            term = _format_term(m)
    if term and not _HAS_TERM_RE.search(title):
        title = f"{term} {title}"
    return title


def _format_term(m: re.Match) -> str:
    """ "fall of 2026" / "2026 Fall" → "Fall 2026" (groups as in _LEADING_TERM_RE/_TERM_RE)."""
    season = (m.group(1) or m.group(4)).capitalize()
    year = m.group(2) or m.group(3)
    return f"{season} {year}" if year else season


def _is_lowercase_role(word: str) -> bool:
    # The word or its last part: "interns", "press/intern", but not "self-starter"
    return bool(_LOWERCASE_ROLE_RE.fullmatch(re.split(r"[/-]", word.rstrip(",;"))[-1]))


def _capitalized_run(words: list[str]) -> str | None:
    """Take capitalized words from the start: "Staff Assistant to join" → "Staff Assistant"."""
    run: list[str] = []
    for word in words:
        bare = word.rstrip(",;")
        if not (
            bare[:1].isupper()
            or bare[:1].isdigit()
            or bare.lower() in _CONNECTORS
            or _is_lowercase_role(bare)  # "Legislative intern"
            or re.fullmatch(r"\([A-Z]{2,6}\)", bare)  # "Professional Staff Member (PSM)"
        ):
            break
        run.append(_title_case(bare) if _is_lowercase_role(bare) else bare)
        if bare != word:  # a comma ends the title
            break
    while run and run[-1].lower() in _CONNECTORS:
        run.pop()
    return " ".join(run) or None


def _is_plausible_title(title: str) -> bool:
    return (
        3 <= len(title) <= 100
        and len(title.split()) <= 10
        and not _ORG_RE.search(title)
        and not re.search(r"\b(?:Member|Office|Committee)['’]s\b", title)  # "Member’s chief policy advisor"
        and not _is_section_header(title)
    )


def _is_section_header(line: str) -> bool:
    if line.rstrip().endswith(":"):
        return True
    words = re.findall(r"[a-z]+", line.lower())
    return bool(words) and (
        words[-1] in _HEADER_LAST_WORDS or all(w in _HEADER_WORDS for w in words)
    )


def _looks_like_title_line(line: str) -> bool:
    """Title Case, no colon, not a section header: "Fall 2026 Interns", "Digital Director"."""
    if ":" in line or _is_section_header(line):
        return False
    for word in line.split():
        first_letter = next((c for c in word if c.isalpha()), "")
        if first_letter.islower() and word.strip("(),").lower() not in _SMALL_WORDS:
            return False
    return True


def _fix_all_caps(title: str) -> str:
    return _title_case(title) if title.isupper() else title


def _title_case(text: str) -> str:
    """ "DISTRICT PRESS/DIGITAL ASSISTANT" → "District Press/Digital Assistant"."""
    words = []
    for i, word in enumerate(text.split()):
        if word.strip("(),") in _ACRONYMS or "." in word.rstrip("."):  # "IT", "D.C."
            words.append(word)
        elif i and word.lower() in _SMALL_WORDS:
            words.append(word.lower())
        else:
            words.append(
                re.sub(r"(^|[/(-])([a-z])", lambda m: m.group(1) + m.group(2).upper(), word.lower())
            )
    return " ".join(words)


_ADJ_RE = re.compile(
    r"^(?:experienced|innovative|creative|dynamic|motivated|dedicated|"
    r"detail[\s-]oriented|organized|strategic|seasoned|talented|qualified|"
    r"energetic|proactive|enthusiastic|driven|paid|unpaid|seasonal|"
    r"short[\s-]term|long[\s-]term|in[\s-]person|entry[\s-]level|"
    r"highly\s+\w+|full[\s-]time|part[\s-]time|open|hardworking|reliable|diligent|"
    r"[A-Z][\w.]*-based|(?:and|or)\s+[\w-]+)[,;\s]+",
    re.IGNORECASE,
)


def _strip_leading_qualifiers(title: str) -> str:
    """Strip leading adjective lists from an extracted title.

    Handles both space-separated ("experienced Legislative Director") and
    comma-separated ("organized, confident, and experienced Legislative Director").
    """
    # First, strip comma-separated lowercase qualifier lists that precede
    # a capitalized title, e.g. "organized, confident, collaborative, and
    # experienced Legislative Director" → "Legislative Director"
    title = re.sub(
        r"^(?:[a-z][\w-]*(?:\s+[a-z][\w-]*)?,\s+)+(?:and\s+)?[a-z][\w-]*(?:\s+[a-z][\w-]*)?\s+",
        "", title,
    )
    # Then strip any remaining individual leading adjectives
    while _ADJ_RE.match(title):
        title = _ADJ_RE.sub("", title, count=1)
    return title


def _extract_title_from_lines(chunk: str, mem_id: str) -> str | None:
    """Fallback title extraction from prominent lines near the MEM ID."""
    lines = chunk.split("\n")
    # Skip the MEM ID line, look at subsequent lines for a short title-like line
    for line in lines[1:10]:
        line = line.strip()
        # Skip empty lines, long lines (descriptions), and common non-title lines
        if not line or len(line) > 80 or len(line) < 5:
            continue
        # Skip lines that look like sections
        if line.upper().startswith(("ESSENTIAL", "EDUCATION", "SALARY", "QUALIFICATIONS",
                                    "SKILLS", "WORKING", "BENEFITS", "HOW TO", "TO APPLY",
                                    "NOTICE", "APPLICANT")):
            continue
        # A short Title Case line near the top that isn't a sentence fragment
        # ("communicate and liaise with ...") or an office name is likely a title
        if (
            not line.endswith((".", ";"))
            and _looks_like_title_line(line)
            and not _ORG_RE.search(line)
        ):
            return _fix_all_caps(line)
    return None


def _extract_location(chunk: str) -> str | None:
    """Extract location from the listing text."""
    m = _LOCATION_PATTERN.search(chunk)
    if m:
        # "Washington, DC. In person when the House is in session ..." → the first
        # sentence (but not the stop in "D.C.")
        loc = re.split(r"(?<!\b[A-Z])\.\s", m.group(1).strip())[0]
        return loc.strip().rstrip(".,;")
    return None


def _extract_salary_text(chunk: str) -> str | None:
    """Extract raw salary text for later parsing."""
    m = _SALARY_RANGE_PATTERN.search(chunk)
    if m:
        return m.group(1).strip()
    return None
