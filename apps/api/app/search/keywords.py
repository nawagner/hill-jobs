"""Keyword search: which jobs match, in what order, and fixing misspelled searches."""

import re
from collections import Counter

from rapidfuzz import process
from rapidfuzz.distance import OSA
from sqlalchemy import ColumnElement, and_, case, false, func, select
from sqlalchemy.orm import Session

from app.data.member_data import MEMBERS
from app.data.states import STATE_NAMES
from app.models.jobs import Job

# Postgres stems "internal" and "international" to "intern", so its search for
# the site's most common keyword also finds jobs that have nothing to do with
# interns. "internship" has a stem of its own, and misses "interns".
_INTERN = re.compile(r"\bintern(?:s|ships?)?\b", re.I)
_INTERN_SQL = r"(^|[^a-z])intern(s|ships?)?([^a-z]|$)"

_WORD = re.compile(r"[^\W\d_]+")
# Shorter words have too many neighbors: "army" is one letter from "arms".
_MIN_CORRECTED_LENGTH = 4
# Enough for a real search; keeps a pasted page from running hundreds of queries.
_MAX_CORRECTED_WORDS = 8


def keyword_match(session: Session, q: str) -> ColumnElement[bool]:
    """SQL condition: the job mentions every word of q."""
    if _is_postgres(session):
        # The same expression as the ix_jobs_search_document index
        return _matches(session, Job.search_document, q)
    return _matches(session, _joined(Job.title, Job.source_organization, Job.location_text, Job.description_text), q)


def keyword_rank(session: Session, q: str) -> ColumnElement[int]:
    """SQL sort key: 0 if the title has every word of q, 1 if the title,
    employer and location do, 2 if it takes the description.

    Groups rather than a score, so the newest jobs still come first within each.
    """
    return case(
        (_matches(session, Job.title, q), 0),
        (_matches(session, _joined(Job.title, Job.source_organization, Job.location_text), q), 1),
        else_=2,
    )


def correct_spelling(session: Session, q: str) -> str | None:
    """q with misspelled words replaced, or None if it has none or can't be fixed.

    A word is misspelled if no job, open or closed, mentions it and it isn't a
    member of Congress or a state. It becomes the nearest word in an open job's
    title or employer. If any word has no near match the search is left alone,
    so a name we don't know doesn't turn into someone else's jobs.
    """
    words = list(dict.fromkeys(w.lower() for w in _WORD.findall(q)))
    if len(words) > _MAX_CORRECTED_WORDS:
        return None
    unknown = [
        w for w in words
        if len(w) >= _MIN_CORRECTED_LENGTH and w not in _KNOWN_NAMES and not _mentioned(session, w)
    ]
    if not unknown:
        return None

    counts = Counter(
        word
        for title, employer in session.execute(
            select(Job.title, Job.source_organization).where(Job.status != "closed")
        )
        for word in _WORD.findall(f"{title} {employer}".lower())
        if len(word) >= _MIN_CORRECTED_LENGTH
    )
    fixes: dict[str, str] = {}
    for word in unknown:
        near = process.extract(
            word,
            # Typos rarely change the first letter; "gina" isn't "dina".
            [w for w in counts if w[0] == word[0]],
            scorer=OSA.distance,
            score_cutoff=1 if len(word) < 8 else 2,
            limit=None,
        )
        if not near:
            return None
        fixes[word] = min(near, key=lambda n: (n[1], -counts[n[0]], n[0]))[0]
    return _WORD.sub(lambda m: fixes.get(m[0].lower(), m[0]), q)


def _member_and_state_words() -> frozenset[str]:
    names = [m[key] or "" for m in MEMBERS for key in ("first", "last", "official_full")]
    return frozenset(
        word for name in (*names, *STATE_NAMES.values()) for word in _WORD.findall(name.lower())
    )


_KNOWN_NAMES = _member_and_state_words()


def _mentioned(session: Session, word: str) -> bool:
    if _is_postgres(session):
        # Postgres drops words like "with" from searches, so they never match a job.
        if not session.scalar(select(func.numnode(func.plainto_tsquery("english", word)))):
            return True
    return session.execute(select(Job.id).where(keyword_match(session, word)).limit(1)).first() is not None


def _is_postgres(session: Session) -> bool:
    return session.bind is not None and session.bind.dialect.name == "postgresql"


def _joined(*columns) -> ColumnElement[str]:
    text = func.coalesce(columns[0], "")
    for column in columns[1:]:
        text = text + " " + func.coalesce(column, "")
    return text


def _matches(session: Session, text, q: str) -> ColumnElement[bool]:
    conditions = []
    rest = _INTERN.sub(" ", q).strip()
    interns = rest != q.strip()

    if _is_postgres(session):
        vector = func.to_tsvector("english", func.coalesce(text, ""))
        if interns:
            # The index finds candidates; the pattern drops the "internal" ones.
            conditions.append(vector.op("@@")(func.to_tsquery("english", "intern | internship")))
            conditions.append(func.lower(text).regexp_match(_INTERN_SQL))
        if rest or not interns:
            conditions.append(vector.op("@@")(func.plainto_tsquery("english", rest)))
    else:
        # SQLite, in the unit tests
        if interns:
            conditions.append(func.lower(text).regexp_match(_INTERN_SQL))
        conditions.extend(text.ilike(f"%{word}%") for word in rest.split())
    return and_(*conditions) if conditions else false()
