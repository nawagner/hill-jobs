import json
from pathlib import Path

from app.ingest.adapters.house_dems_resumebank import (
    parse_jobs,
    _normalize_employment_type,
)

FIXTURES = Path(__file__).parent.parent / "fixtures" / "house_dems_resumebank"


def _load_fixture():
    data = json.loads((FIXTURES / "api_jobs.json").read_text())
    return parse_jobs(data)


def test_parse_jobs():
    jobs = _load_fixture()
    assert len(jobs) == 4

    for job in jobs:
        assert job.source_system == "house-dems-resumebank"

    assert jobs[0].source_organization == "Rep. Emanuel Cleaver"
    assert jobs[1].source_organization == "Rep. Christian D. Menefee"
    assert jobs[2].source_organization == "Rep. Pramila Jayapal"
    assert jobs[3].source_organization == "Rep. Debbie Dingell"


def test_field_mapping():
    jobs = _load_fixture()
    intern = jobs[0]  # Summer 2026 Internship

    assert intern.source_job_id == "994766"
    assert intern.title == "Summer 2026 Internship"
    assert intern.source_url == "https://resumebank.domewatch.us/jobs/994766"
    assert intern.posted_at is not None
    assert intern.closing_at is not None
    assert intern.description_html.startswith("<p>")
    assert "<" not in intern.description_text  # no HTML tags in plain text
    assert "Cleaver" in intern.description_text
    assert intern.raw_payload["id"] == 994766


def test_closing_date_parsed():
    jobs = _load_fixture()
    # First job has validThrough = "2026-03-19T00:00:00.000Z"
    assert jobs[0].closing_at is not None
    assert jobs[0].closing_at.year == 2026
    assert jobs[0].closing_at.month == 3
    assert jobs[0].closing_at.day == 19


def test_closing_date_null():
    jobs = _load_fixture()
    # Fourth job (Dingell) has validThrough = null
    dingell = jobs[3]
    assert dingell.closing_at is None


def test_normalize_employment_type():
    assert _normalize_employment_type("FULL_TIME") == "Full Time"
    assert _normalize_employment_type("Full Time") == "Full Time"
    assert _normalize_employment_type("Intern") == "Intern"
    assert _normalize_employment_type("Volunteer") == "Volunteer"
    assert _normalize_employment_type("") is None
    assert _normalize_employment_type(None) is None


def test_employment_type_in_jobs():
    jobs = _load_fixture()
    assert jobs[0].employment_type == "Intern"
    assert jobs[1].employment_type is None  # empty string -> None
    assert jobs[2].employment_type == "Full Time"
    assert jobs[3].employment_type == "Full Time"  # FULL_TIME -> Full Time


def test_location_from_job_location():
    jobs = _load_fixture()
    # First 3 have empty jobLocation {}
    assert jobs[0].location_text is None
    assert jobs[1].location_text is None
    # Fourth has addressLocality/addressRegion
    assert jobs[3].location_text == "Washington, DC"


def test_salary_from_base_salary():
    jobs = _load_fixture()
    # Third job (Staff Assistant) has baseSalary with value "60,000" and unitText "YEAR"
    staff_asst = jobs[2]
    assert staff_asst.salary_min == 60_000
    assert staff_asst.salary_max == 60_000
    assert staff_asst.salary_period == "yearly"


def test_salary_empty_value_is_none():
    jobs = _load_fixture()
    # First job (Internship) has baseSalary with empty value ""
    intern = jobs[0]
    assert intern.salary_min is None
    assert intern.salary_max is None
    assert intern.salary_period is None


def test_empty_input():
    jobs = parse_jobs([])
    assert jobs == []


# --- Location: the feed almost never fills jobLocation ------------------------

from app.ingest.adapters.house_dems_resumebank import infer_location  # noqa: E402


def test_feed_location_is_used_when_present():
    item = json.loads((FIXTURES / "api_jobs.json").read_text())[0]
    item["jobLocation"] = {"@type": "Place", "address": {"addressLocality": "Washington", "addressRegion": "DC"}}
    assert parse_jobs([item])[0].location_text == "Washington, DC"


def test_location_read_from_the_posting():
    cases = [
        # Named D.C. office
        ("Press Secretary", "Congressman Henry Cuellar is seeking a Press Secretary for his Washington, D.C. office.",
         "Rep. Henry Cuellar", "Washington, DC"),
        # A district title wins over a mention of D.C.
        ("District Director", "Congresswoman Susie Lee (NV-03) seeks a District Director. Reports to the "
         "Chief of Staff in Washington, D.C.", "Rep. Susie Lee", "Nevada"),
        # District office only: state from the member list
        ("Staff Assistant", "The office seeks a Staff Assistant for the district office.", "Rep. Norma Torres",
         "California"),
        # District office only: state from the first sentence, or from the member list
        ("District Representative", "Massachusetts Democratic Congressman-elect seeks a District Representative "
         "based in the district office.", "Massachusetts Democratic Congressman-elect", "Massachusetts"),
        ("District Representative", "Congressman-elect Dan Koh seeks a District Representative based in the "
         "district office.", "Congressman-elect Dan Koh", "Massachusetts"),
        # Mentions both, not a district title: the D.C. job
        ("Legislative Assistant", "Based in the Washington, DC, office, the LA will coordinate with the district "
         "office.", "Rep. Jessica Killin", "Washington, DC"),
        # Committee staff
        ("Communications Assistant", "The House Veterans' Affairs Committee Democrats are hiring.",
         "House Veterans' Affairs Committee Democrats", "Washington, DC"),
        # Unknown: a member's office that doesn't say where
        ("Legislative Director", "Congresswoman Marcy Kaptur seeks a Legislative Director.", "Rep. Marcy Kaptur",
         None),
        # Unknown: a district job whose state can't be found
        ("District Director", "The District Director leads the Member's district operations.", "House Democrats",
         None),
        # "Washington" alone is the member's state name, not D.C.: not matched
        ("District Director", "A Washington Democrat seeks a District Director.", "House Democrats", None),
        # Passing mentions say nothing about where the job is
        ("Scheduler", "Manage the Member's DC and district schedules and coordinate with the district office.",
         "Rep. Norma Torres", None),
        ("Legislative Assistant", "Congressman Brad Sherman (CA-32) seeks an LA who will work with the district "
         "office on constituent casework.", "Rep. Brad Sherman", None),
        ("Staff Assistant", "Congresswoman Susie Lee seeks a Staff Assistant for her Las Vegas office. Occasional "
         "travel to Washington, D.C.", "Rep. Susie Lee", None),
        # The position's own D.C. office beats a "constituent" title
        ("Constituent Correspondence Manager", "Representative Judy Chu (CA-28) seeks a Constituent Correspondence "
         "Manager for her Washington, D.C. office.", "Rep. Judy Chu", "Washington, DC"),
        # A member-elect's office isn't committee staff
        ("Communications Director", "Congresswoman-elect Jane Doe seeks a Communications Director.",
         "Congresswoman-elect Jane Doe", None),
        ("Communications Director", "Congresswoman-elect Jane Doe (TX-15) seeks a Communications Director based "
         "in the district.", "Congresswoman-elect Jane Doe", None),
        # The position's district office, named with its city
        ("Field Representative", "The Office of Congresswoman Norma Torres seeks a Field Representative for her "
         "Ontario, California district office.", "Rep. Norma Torres", "California"),
        ("Communications Professional", "Congressman Jake Auchincloss (D-MA) seeks a district-based "
         "communications professional.", "Rep. Jake Auchincloss", "Massachusetts"),
        ("Legislative Director", "Congresswoman Ayanna Pressley (MA-7) seeks a Legislative Director based in the "
         "Congresswoman’s Washington, DC office.", "Rep. Ayanna Pressley", "Washington, DC"),
        ("Digital Manager", "The Office of Congressman George Whitesides (CA-27) seeks a Digital Manager to be "
         "based in his Washington, D.C.", "Rep. George Whitesides", "Washington, DC"),
        # "DC-based events" and "DC staff" describe the office's work, not this position
        ("Press Secretary", "Work with the Communications Director and a DC-based digital strategist.",
         "Rep. Steven Horsford", None),
        ("Director of Communications", "Plans press conferences and major DC- and district-based events.",
         "Rep. Steven Horsford", None),
        ("Scheduler", "Work closely with the Member, DC staff, and District staff.", "Rep. Marcy Kaptur", None),
        ("Legislative Intern", "Interns support the D.C. office by answering phones.", "Rep. Lateefah Simon",
         "Washington, DC"),
        ("Communications Professional", "DISTRICT-BASED COMMUNICATIONS PROFESSIONAL Congressman Jake Auchincloss "
         "(D-MA) seeks ...", "Rep. Jake Auchincloss", "Massachusetts"),
        ("Spring Internship", "Hiring full-time Spring 2027 interns in her DC office.", "Rep. Lateefah Simon",
         "Washington, DC"),
        # Working with the district office isn't working in it
        ("Legislative Assistant", "The LA will work in coordination with the district office on casework.",
         "Rep. Brad Sherman", None),
        ("Scheduler", "The Scheduler works in close partnership with the district office.", "Rep. Norma Torres",
         None),
        ("Staff Assistant", "Serve as a liaison for constituents and the district office.", "Rep. Norma Torres",
         None),
        ("Press Assistant", "Assisting in outreach at the district office events.", "Rep. Norma Torres", None),
        ("Caseworker Assistant", "This position works out of the Los Angeles district office.", "Rep. Judy Chu",
         "California"),
        ("Staff Assistant", "Seeks a Staff Assistant to work in her district office.", "Rep. Norma Torres",
         "California"),
        # Caucus and leadership staff
        ("Policy Director", "The caucus seeks a Policy Director.", "Congressional Hispanic Caucus", "Washington, DC"),
    ]
    for title, description, org, expected in cases:
        assert infer_location(title, description, org) == expected, (title, org)
