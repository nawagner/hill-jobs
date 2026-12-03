from datetime import datetime, timezone

from app.ingest.upsert_jobs import upsert_jobs, _normalize_for_matching
from app.models.jobs import Job
from app.schemas.ingest import SourceJob


def _make_source_job(**overrides) -> SourceJob:
    defaults = dict(
        source_system="test-source",
        source_organization="Test Org",
        source_job_id="J100",
        source_url="https://example.com/j100",
        title="Software Engineer",
        description_html="<p>Build things</p>",
        description_text="Build things",
        raw_payload={"id": "J100"},
    )
    defaults.update(overrides)
    return SourceJob(**defaults)


def test_normalize_for_matching():
    assert _normalize_for_matching("Rep. Jane Smith") == "rep jane smith"
    assert _normalize_for_matching("  Rep.  Jane   Smith  ") == "rep jane smith"
    assert _normalize_for_matching("Rep. Jane Smith's Office") == "rep jane smiths office"


def test_hvaps_skipped_when_domewatch_exists(db_session):
    """HVAPS job should be skipped if Domewatch already has the same title+org."""
    now = datetime.now(timezone.utc)

    # Insert a Domewatch job first
    domewatch_job = _make_source_job(
        source_system="house-dems-resumebank",
        source_job_id="DW-123",
        source_organization="Rep. Joyce Beatty",
        title="Communications Director",
    )
    result1 = upsert_jobs(db_session, [domewatch_job], now)
    assert result1.created == 1

    # Now try to insert the same job from HVAPS
    hvaps_job = _make_source_job(
        source_system="house-hvaps",
        source_job_id="MEM-072-26",
        source_organization="Rep. Joyce Beatty",
        title="Communications Director",
    )
    result2 = upsert_jobs(db_session, [hvaps_job], now)
    assert result2.skipped == 1
    assert result2.created == 0

    # Only one job should exist in DB
    jobs = db_session.query(Job).all()
    assert len(jobs) == 1
    assert jobs[0].source_system == "house-dems-resumebank"


def test_domewatch_skipped_when_hvaps_exists(db_session):
    """Domewatch job should be skipped if HVAPS already has the same title+org."""
    now = datetime.now(timezone.utc)

    # Insert HVAPS job first
    hvaps_job = _make_source_job(
        source_system="house-hvaps",
        source_job_id="MEM-072-26",
        source_organization="Rep. Joyce Beatty",
        title="Communications Director",
    )
    result1 = upsert_jobs(db_session, [hvaps_job], now)
    assert result1.created == 1

    # Now try to insert the same job from Domewatch
    domewatch_job = _make_source_job(
        source_system="house-dems-resumebank",
        source_job_id="DW-123",
        source_organization="Rep. Joyce Beatty",
        title="Communications Director",
    )
    result2 = upsert_jobs(db_session, [domewatch_job], now)
    assert result2.skipped == 1
    assert result2.created == 0


def test_no_cross_source_dedup_for_different_title(db_session):
    """Different titles at the same org should NOT be deduplicated."""
    now = datetime.now(timezone.utc)

    domewatch_job = _make_source_job(
        source_system="house-dems-resumebank",
        source_job_id="DW-123",
        source_organization="Rep. Joyce Beatty",
        title="Communications Director",
    )
    upsert_jobs(db_session, [domewatch_job], now)

    hvaps_job = _make_source_job(
        source_system="house-hvaps",
        source_job_id="MEM-072-26",
        source_organization="Rep. Joyce Beatty",
        title="Legislative Assistant",
    )
    result = upsert_jobs(db_session, [hvaps_job], now)
    assert result.created == 1
    assert result.skipped == 0

    jobs = db_session.query(Job).all()
    assert len(jobs) == 2


def test_no_cross_source_dedup_for_unrelated_sources(db_session):
    """Cross-source dedup should NOT fire for unrelated source systems."""
    now = datetime.now(timezone.utc)

    senate_job = _make_source_job(
        source_system="senate-webscribble",
        source_job_id="SEN-100",
        source_organization="Senate Committee on Finance",
        title="Staff Assistant",
    )
    upsert_jobs(db_session, [senate_job], now)

    hvaps_job = _make_source_job(
        source_system="house-hvaps",
        source_job_id="MEM-072-26",
        source_organization="Senate Committee on Finance",
        title="Staff Assistant",
    )
    result = upsert_jobs(db_session, [hvaps_job], now)
    # Senate is not in the cross-source pairs, so no dedup
    assert result.created == 1
    assert result.skipped == 0


def test_closed_domewatch_job_does_not_block_hvaps(db_session):
    """A closed Domewatch job should NOT prevent HVAPS from inserting."""
    now = datetime.now(timezone.utc)

    domewatch_job = _make_source_job(
        source_system="house-dems-resumebank",
        source_job_id="DW-123",
        source_organization="Rep. Joyce Beatty",
        title="Communications Director",
    )
    upsert_jobs(db_session, [domewatch_job], now)

    # Close the Domewatch job
    job = db_session.query(Job).first()
    job.status = "closed"
    db_session.commit()

    # HVAPS should insert since the Domewatch job is closed
    hvaps_job = _make_source_job(
        source_system="house-hvaps",
        source_job_id="MEM-072-26",
        source_organization="Rep. Joyce Beatty",
        title="Communications Director",
    )
    result = upsert_jobs(db_session, [hvaps_job], now)
    assert result.created == 1
    assert result.skipped == 0


def test_hvaps_title_fix_updates_existing_row(db_session):
    """A better parsed title updates the existing HVAPS row (matched by MEM number)
    instead of inserting a new one, even when Domewatch now has the same title."""
    t1 = datetime(2026, 10, 1, tzinfo=timezone.utc)
    t2 = datetime(2026, 10, 2, tzinfo=timezone.utc)

    hvaps_kwargs = dict(
        source_system="house-hvaps",
        source_job_id="MEM-293-26",
        source_organization="Rep. Dina Titus",
    )
    upsert_jobs(db_session, [_make_source_job(**hvaps_kwargs, title="Unknown Position")], t1)
    upsert_jobs(db_session, [_make_source_job(
        source_system="house-dems-resumebank",
        source_job_id="DW-500",
        source_organization="Rep. Dina Titus",
        title="Spring 2027 Internship",
    )], t1)

    result = upsert_jobs(
        db_session, [_make_source_job(**hvaps_kwargs, title="Spring 2027 Internship")], t2
    )
    assert (result.updated, result.created, result.skipped) == (1, 0, 0)

    hvaps_jobs = db_session.query(Job).filter_by(source_system="house-hvaps").all()
    assert len(hvaps_jobs) == 1
    assert hvaps_jobs[0].title == "Spring 2027 Internship"
    assert hvaps_jobs[0].slug == "house-hvaps-mem-293-26"


def test_hvaps_internship_not_deduped_against_other_term(db_session):
    """HVAPS internship titles carry their term, so a different term isn't a duplicate."""
    now = datetime.now(timezone.utc)

    upsert_jobs(db_session, [_make_source_job(
        source_system="house-dems-resumebank",
        source_job_id="DW-123",
        source_organization="Rep. Joaquin Castro",
        title="Legislative Internship - Spring 2027",
    )], now)

    result = upsert_jobs(db_session, [_make_source_job(
        source_system="house-hvaps",
        source_job_id="MEM-290-26",
        source_organization="Rep. Joaquin Castro",
        title="Fall 2026 Legislative Internship",
    )], now)
    assert result.created == 1
    assert result.skipped == 0


def test_dedup_matches_one_member_spelled_two_ways(db_session):
    """HVAPS canonicalizes "Rep. Hank Johnson" to "Rep. Henry C. Johnson"; still a duplicate."""
    now = datetime.now(timezone.utc)
    upsert_jobs(db_session, [_make_source_job(
        source_system="house-dems-resumebank",
        source_job_id="DW-9",
        source_organization="Rep. Hank Johnson",
        title="Legislative Assistant",
    )], now)
    result = upsert_jobs(db_session, [_make_source_job(
        source_system="house-hvaps",
        source_job_id="MEM-9",
        source_organization="Rep. Henry C. Johnson",
        title="Legislative Assistant",
    )], now)
    assert result.skipped == 1


def test_dedup_does_not_join_two_members_with_one_last_name(db_session):
    now = datetime.now(timezone.utc)
    upsert_jobs(db_session, [_make_source_job(
        source_system="house-dems-resumebank",
        source_job_id="DW-10",
        source_organization="Rep. Robert Garcia",
        title="Scheduler",
    )], now)
    result = upsert_jobs(db_session, [_make_source_job(
        source_system="house-hvaps",
        source_job_id="MEM-10",
        source_organization="Rep. Sylvia R. Garcia",
        title="Scheduler",
    )], now)
    assert result.created == 1


def test_hvaps_committee_matches_domewatch_spelling(db_session):
    """HVAPS and Domewatch spell one committee's staff differently; it's still one job."""
    now = datetime.now(timezone.utc)
    domewatch_job = _make_source_job(
        source_system="house-dems-resumebank",
        source_job_id="DW-500",
        source_organization="House Energy and Commerce Committee",
        title="Law Clerk",
    )
    assert upsert_jobs(db_session, [domewatch_job], now).created == 1

    hvaps_job = _make_source_job(
        source_system="house-hvaps",
        source_job_id="MEM-336-26",
        source_organization="House Energy and Commerce Committee - Democrats",
        title="Law Clerk",
    )
    result = upsert_jobs(db_session, [hvaps_job], now)
    assert result.skipped == 1
    assert result.created == 0


def test_hvaps_different_committees_not_deduped(db_session):
    now = datetime.now(timezone.utc)
    domewatch_job = _make_source_job(
        source_system="house-dems-resumebank",
        source_job_id="DW-501",
        source_organization="House Judiciary Committee",
        title="Law Clerk",
    )
    assert upsert_jobs(db_session, [domewatch_job], now).created == 1

    hvaps_job = _make_source_job(
        source_system="house-hvaps",
        source_job_id="MEM-337-26",
        source_organization="House Energy and Commerce Committee - Democrats",
        title="Law Clerk",
    )
    assert upsert_jobs(db_session, [hvaps_job], now).created == 1
