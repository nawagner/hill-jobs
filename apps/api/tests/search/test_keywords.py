"""Keyword search, run on SQLite and, where TEST_POSTGRES_URL is set, on Postgres.

Production searches with Postgres's own text search, which SQLite doesn't have,
so GitHub Actions must run both. Point TEST_POSTGRES_URL at an empty scratch
database: its tables are created and dropped.
"""

import os
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.db import Base
from app.models.jobs import Job
from app.search.keywords import correct_spelling
from app.search.query_jobs import query_jobs

NOW = datetime.now(timezone.utc)


@pytest.fixture(params=["sqlite", "postgresql"])
def session(request):
    url = "sqlite:///:memory:"
    if request.param == "postgresql":
        url = os.environ.get("TEST_POSTGRES_URL")
        if not url:
            if os.environ.get("GITHUB_ACTIONS"):
                pytest.fail("TEST_POSTGRES_URL is not set")
            pytest.skip("TEST_POSTGRES_URL is not set")
    engine = create_engine(url)
    Base.metadata.create_all(engine)
    try:
        with Session(engine) as session:
            yield session
    finally:
        Base.metadata.drop_all(engine)
        engine.dispose()


def _add(session, *jobs: tuple[str, str, str, int], status: str = "open") -> None:
    """Add (title, employer, description, days ago) jobs; the title is also the slug."""
    for title, employer, description, days_ago in jobs:
        session.add(
            Job(
                slug=title,
                title=title,
                source_organization=employer,
                source_system="senate-webscribble",
                source_job_id=title,
                source_url="https://example.com",
                status=status,
                role_kind="operations",
                location_text="Washington, DC",
                description_html=f"<p>{description}</p>",
                description_text=description,
                search_document=f"{title} {employer} Washington, DC {description}",
                posted_at=NOW - timedelta(days=days_ago),
            )
        )
    session.commit()


def _titles(session, q: str) -> list[str]:
    return [job.title for job in query_jobs(session, q=q)[0]]


def test_title_matches_come_first_then_employer_then_description(session):
    _add(
        session,
        ("Staff Assistant", "Senator Andy Kim", "Works with our counsel", 1),
        ("Clerk", "Office of Senate Legal Counsel", "Files papers", 3),
        ("Counsel", "Senator Andy Kim", "Drafts bills", 20),
        ("Chief Counsel", "Senator Andy Kim", "Leads a team", 5),
        ("Scheduler", "Senator Andy Kim", "Keeps the calendar", 0),
    )
    assert _titles(session, "counsel") == ["Chief Counsel", "Counsel", "Clerk", "Staff Assistant"]


@pytest.mark.parametrize("q", ["intern", "Interns", "internship", "internships"])
def test_intern_searches_find_every_internship_and_nothing_internal(session, q):
    _add(
        session,
        ("Press Intern", "Senator Andy Kim", "Writes clips", 1),
        ("Spring Interns", "Senator Andy Kim", "Answers phones", 2),
        ("Summer Internship", "Senator Andy Kim", "Gives tours", 3),
        ("Staff Assistant", "Senator Andy Kim", "Supervises interns", 0),
        ("Auditor", "Senate Sergeant at Arms", "Reviews internal controls", 0),
        ("Policy Advisor", "Senator Andy Kim", "Covers international trade", 0),
    )
    assert _titles(session, q) == ["Press Intern", "Spring Interns", "Summer Internship", "Staff Assistant"]


def test_intern_with_other_words_needs_them_all(session):
    _add(
        session,
        ("Press Intern", "Senator Andy Kim", "Writes clips", 1),
        ("Summer Internship", "Senator Andy Kim", "Gives tours", 3),
    )
    assert _titles(session, "summer intern") == ["Summer Internship"]


def test_correct_spelling_fixes_typos(session):
    _add(
        session,
        ("Legislative Assistant", "Senator Andy Kim", "Covers foreign policy", 1),
        ("Foreign Policy Advisor", "Congressman-elect Scott Wiener", "Advises", 1),
        ("Summer Internship", "Senator Andy Kim", "Gives tours", 1),
    )
    assert correct_spelling(session, "Legislative Assisant") == "Legislative assistant"
    assert correct_spelling(session, "foregin") == "foreign"
    assert correct_spelling(session, "interships") == "internship"
    assert correct_spelling(session, "scott weiner") == "scott wiener"


@pytest.mark.parametrize(
    "q",
    [
        "legislative assistant",  # nothing misspelled
        "disinformation",  # a real word, not a typo of "information"
        "schumer",  # a member with no jobs, not a typo of "schuler"
        "iowa",  # a state with no jobs
        "gina",  # the first letter of "dina" isn't a typo
        "forein nonesuch",  # one fixable word, one unknown name
        "curator",  # only in a closed job
        "with",  # Postgres drops it from searches
        "!!!",
        " ".join(["foregin"] + [f"word{c}" for c in "abcdefgh"]),  # too long to be a search
    ],
)
def test_correct_spelling_leaves_other_searches_alone(session, q):
    _add(
        session,
        ("Legislative Assistant", "Senator Dina Schuler", "Covers foreign policy with care", 1),
        ("Foreign Information Curation Lead", "Iona Office", "Leads", 1),
    )
    _add(session, ("Museum Curator", "Library of Congress", "Curates", 90), status="closed")
    assert correct_spelling(session, q) is None
