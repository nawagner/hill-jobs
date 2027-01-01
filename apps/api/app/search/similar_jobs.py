"""Open jobs to suggest on the page of a job that has closed."""

import re
from datetime import datetime, timezone

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.data.members import employer_party
from app.data.organizations import employer_organization
from app.models.jobs import Job

_IGNORED_WORDS = {"a", "an", "and", "for", "in", "of", "or", "the", "to", "with"}


def _title_words(title: str) -> set[str]:
    """Words that say what the job is: "Press Internships" -> {"press", "intern"}."""
    words = set()
    for word in re.findall(r"[a-z]+", title.lower()):
        if word in _IGNORED_WORDS:
            continue
        if len(word) > 3 and word.endswith("s") and not word.endswith("ss"):
            word = word[:-1]
        words.add("intern" if word == "internship" else word)
    return words


def similar_jobs(session: Session, job: Job, *, limit: int = 4) -> list[Job]:
    """Open jobs most like this one, best match first.

    A candidate must share a word of the title or the category. Operations alone
    isn't enough, since it holds everything from schedulers to electricians.
    Internships only match internships. Title counts most, then category and
    party: someone who wanted one party's office rarely wants the other's.
    Newer jobs win ties.
    """
    words = _title_words(job.title)
    party = employer_party(job.source_system, job.source_organization)
    organization = employer_organization(job.source_system, job.source_organization)

    # Only the columns the score needs; descriptions are large.
    rows = session.execute(
        select(
            Job.id,
            Job.title,
            Job.role_kind,
            Job.source_system,
            Job.source_organization,
            func.coalesce(Job.posted_at, Job.first_seen_at).label("posted_on"),
            Job.closing_at,
        ).where(Job.status == "open", Job.id != job.id)
    ).all()

    # Most closing dates are stored as midnight, so a job closing today is still open.
    today = datetime.now(timezone.utc).date()
    scored = []
    for row in rows:
        if row.closing_at and row.closing_at.date() < today:
            continue
        other_words = _title_words(row.title)
        if ("intern" in words) != ("intern" in other_words):
            continue
        shared = len(words & other_words)
        same_kind = row.role_kind == job.role_kind
        if not shared and not (same_kind and job.role_kind != "operations"):
            continue
        score = 3 * shared / len(words | other_words) if shared else 0
        score += same_kind
        other_party = employer_party(row.source_system, row.source_organization)
        if party and other_party:
            score += 0.75 if party == other_party else -1
        if employer_organization(row.source_system, row.source_organization) == organization:
            score += 0.5
        posted = _utc(row.posted_on).timestamp() if row.posted_on else 0
        scored.append((score, posted, row.id, (row.title, row.source_organization)))

    best: list[int] = []
    seen = set()
    for _, _, job_id, listing in sorted(scored, reverse=True):
        # Some offices post the same opening twice.
        if listing not in seen:
            seen.add(listing)
            best.append(job_id)
        if len(best) == limit:
            break
    if not best:
        return []
    found = {j.id: j for j in session.execute(select(Job).where(Job.id.in_(best))).scalars()}
    return [found[job_id] for job_id in best]


def _utc(value: datetime) -> datetime:
    """SQLite returns naive datetimes; Postgres returns aware ones."""
    return value if value.tzinfo else value.replace(tzinfo=timezone.utc)
