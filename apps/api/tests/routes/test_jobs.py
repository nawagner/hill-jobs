from datetime import datetime, timedelta, timezone

from app.models.jobs import Job


def _seed_jobs(db_session):
    now = datetime.now(timezone.utc)
    jobs = [
        Job(
            slug="senate-101",
            title="Software Engineer",
            source_organization="Senate IT",
            source_system="senate-webscribble",
            source_job_id="101",
            source_url="https://example.com/101",
            status="open",
            role_kind="technology",
            description_html="<p>Build systems</p>",
            description_text="Build systems",
            search_document="Software Engineer Build systems",
            posted_at=now,
        ),
        Job(
            slug="senate-102",
            title="Communications Director",
            source_organization="Senate Press",
            source_system="senate-webscribble",
            source_job_id="102",
            source_url="https://example.com/102",
            status="open",
            role_kind="communications",
            description_html="<p>Manage press</p>",
            description_text="Manage press",
            search_document="Communications Director Manage press",
            posted_at=now,
        ),
        Job(
            slug="loc-201",
            title="Librarian",
            source_organization="Library of Congress",
            source_system="loc-careers",
            source_job_id="201",
            source_url="https://example.com/201",
            status="open",
            role_kind="operations",
            description_html="<p>Catalog books</p>",
            description_text="Catalog books",
            search_document="Librarian Catalog books",
            posted_at=now,
        ),
        Job(
            slug="senate-closed",
            title="Policy Analyst",
            source_organization="Senate IT",
            source_system="senate-webscribble",
            source_job_id="999",
            source_url="https://example.com/999",
            status="closed",
            role_kind="policy",
            description_html="<p>Closed role</p>",
            description_text="Closed role",
            search_document="Policy Analyst Closed role",
            posted_at=now,
        ),
    ]
    for j in jobs:
        db_session.add(j)
    db_session.commit()


def test_list_jobs_excludes_closed(test_client, db_session):
    _seed_jobs(db_session)
    resp = test_client.get("/api/jobs")
    assert resp.status_code == 200
    data = resp.json()
    assert data["total"] == 3
    slugs = [item["slug"] for item in data["items"]]
    assert "senate-closed" not in slugs


def test_list_jobs_filter_by_role_kind(test_client, db_session):
    _seed_jobs(db_session)
    resp = test_client.get("/api/jobs", params={"role_kind": "technology"})
    data = resp.json()
    assert data["total"] == 1
    assert data["items"][0]["slug"] == "senate-101"


def test_list_jobs_filter_by_organization(test_client, db_session):
    _seed_jobs(db_session)
    resp = test_client.get("/api/jobs", params={"organization": "Library of Congress"})
    data = resp.json()
    assert data["total"] == 1
    assert data["items"][0]["slug"] == "loc-201"


def test_list_jobs_keyword_search(test_client, db_session):
    _seed_jobs(db_session)
    resp = test_client.get("/api/jobs", params={"q": "Engineer"})
    data = resp.json()
    assert data["total"] == 1
    assert data["items"][0]["slug"] == "senate-101"


def test_list_jobs_keyword_search_by_organization(test_client, db_session):
    _seed_jobs(db_session)
    resp = test_client.get("/api/jobs", params={"q": "Library of Congress"})
    data = resp.json()
    assert data["total"] == 1
    assert data["items"][0]["slug"] == "loc-201"


def test_get_job_detail(test_client, db_session):
    _seed_jobs(db_session)
    resp = test_client.get("/api/jobs/senate-101")
    assert resp.status_code == 200
    data = resp.json()
    assert data["title"] == "Software Engineer"
    assert data["source_system"] == "senate-webscribble"
    assert data["description_html"] == "<p>Build systems</p>"


def test_get_job_not_found(test_client, db_session):
    resp = test_client.get("/api/jobs/nonexistent")
    assert resp.status_code == 404


def test_list_organizations(test_client, db_session):
    _seed_jobs(db_session)
    resp = test_client.get("/api/organizations")
    assert resp.status_code == 200
    # Top-level organizations only, in the filter's order; Senate IT and
    # Senate Press are both the U.S. Senate.
    assert resp.json() == [{"name": "U.S. Senate"}, {"name": "Library of Congress"}]


def _seed_jobs_with_salaries(db_session):
    now = datetime.now(timezone.utc)
    jobs = [
        Job(
            slug="high-salary",
            title="Senior Advisor",
            source_organization="Senate IT",
            source_system="senate-webscribble",
            source_job_id="301",
            source_url="https://example.com/301",
            status="open",
            role_kind="policy",
            description_html="<p>Advise</p>",
            description_text="Advise",
            posted_at=now,
            salary_min=120000,
            salary_max=150000,
            salary_period="annual",
        ),
        Job(
            slug="mid-salary",
            title="Analyst",
            source_organization="Senate IT",
            source_system="senate-webscribble",
            source_job_id="302",
            source_url="https://example.com/302",
            status="open",
            role_kind="policy",
            description_html="<p>Analyze</p>",
            description_text="Analyze",
            posted_at=now,
            salary_min=60000,
            salary_max=80000,
            salary_period="annual",
        ),
        Job(
            slug="no-salary",
            title="Intern",
            source_organization="Senate IT",
            source_system="senate-webscribble",
            source_job_id="303",
            source_url="https://example.com/303",
            status="open",
            role_kind="operations",
            description_html="<p>Intern</p>",
            description_text="Intern",
            posted_at=now,
        ),
    ]
    for j in jobs:
        db_session.add(j)
    db_session.commit()


def test_salary_filter_has_salary(test_client, db_session):
    _seed_jobs_with_salaries(db_session)
    resp = test_client.get("/api/jobs", params={"salary_min": 0})
    data = resp.json()
    assert data["total"] == 2
    slugs = {item["slug"] for item in data["items"]}
    assert slugs == {"high-salary", "mid-salary"}


def test_salary_filter_minimum_threshold(test_client, db_session):
    _seed_jobs_with_salaries(db_session)
    resp = test_client.get("/api/jobs", params={"salary_min": 100000})
    data = resp.json()
    assert data["total"] == 1
    assert data["items"][0]["slug"] == "high-salary"


def test_list_role_kinds(test_client):
    resp = test_client.get("/api/role-kinds")
    assert resp.status_code == 200
    data = resp.json()
    assert data == ["policy", "communications", "legal", "operations", "technology", "security"]


# --- Party / State / Committee filter tests ---


def _seed_member_jobs(db_session):
    """Seed jobs from actual member names that exist in lookup dicts."""
    now = datetime.now(timezone.utc)
    jobs = [
        Job(
            slug="schiff-la",
            title="Legislative Assistant",
            source_organization="Senator Adam B. Schiff",
            source_system="senate-webscribble",
            source_job_id="401",
            source_url="https://example.com/401",
            status="open",
            role_kind="policy",
            description_html="<p>LA role</p>",
            description_text="LA role",
            posted_at=now,
        ),
        Job(
            slug="collins-la",
            title="Staff Assistant",
            source_organization="Senator Susan M. Collins",
            source_system="senate-webscribble",
            source_job_id="402",
            source_url="https://example.com/402",
            status="open",
            role_kind="operations",
            description_html="<p>SA role</p>",
            description_text="SA role",
            posted_at=now,
        ),
        Job(
            slug="aoc-comms",
            title="Communications Director",
            source_organization="Rep. Alexandria Ocasio-Cortez",
            source_system="house-dems-resumebank",
            source_job_id="403",
            source_url="https://example.com/403",
            status="open",
            role_kind="communications",
            description_html="<p>Comms role</p>",
            description_text="Comms role",
            posted_at=now,
        ),
        Job(
            slug="loc-job",
            title="Archivist",
            source_organization="Library of Congress",
            source_system="loc-careers",
            source_job_id="404",
            source_url="https://example.com/404",
            status="open",
            role_kind="operations",
            description_html="<p>Archive</p>",
            description_text="Archive",
            posted_at=now,
        ),
    ]
    for j in jobs:
        db_session.add(j)
    db_session.commit()


def test_filter_by_party_democrat(test_client, db_session):
    _seed_member_jobs(db_session)
    resp = test_client.get("/api/jobs", params={"party": "D"})
    data = resp.json()
    slugs = {item["slug"] for item in data["items"]}
    assert "schiff-la" in slugs
    assert "aoc-comms" in slugs
    assert "collins-la" not in slugs  # Republican
    assert "loc-job" not in slugs  # Not a member


def test_filter_by_party_republican(test_client, db_session):
    _seed_member_jobs(db_session)
    resp = test_client.get("/api/jobs", params={"party": "R"})
    data = resp.json()
    slugs = {item["slug"] for item in data["items"]}
    assert "collins-la" in slugs
    assert "schiff-la" not in slugs
    assert "aoc-comms" not in slugs


def test_filter_by_state(test_client, db_session):
    _seed_member_jobs(db_session)
    # Schiff and AOC are CA and NY respectively
    resp = test_client.get("/api/jobs", params={"state": "CA"})
    data = resp.json()
    slugs = {item["slug"] for item in data["items"]}
    assert "schiff-la" in slugs
    assert "collins-la" not in slugs  # ME
    assert "aoc-comms" not in slugs  # NY


def test_filter_by_state_excludes_institutional(test_client, db_session):
    _seed_member_jobs(db_session)
    resp = test_client.get("/api/jobs", params={"state": "DC"})
    data = resp.json()
    # No members represent DC in our test data
    assert data["total"] == 0


def test_combined_party_and_state(test_client, db_session):
    _seed_member_jobs(db_session)
    # Democrat + California = only Schiff
    resp = test_client.get("/api/jobs", params={"party": "D", "state": "CA"})
    data = resp.json()
    assert data["total"] == 1
    assert data["items"][0]["slug"] == "schiff-la"


def test_list_states_endpoint(test_client):
    resp = test_client.get("/api/states")
    assert resp.status_code == 200
    data = resp.json()
    assert len(data) > 0
    # Each item has code and name
    assert all("code" in s and "name" in s for s in data)
    # California should be in there
    codes = [s["code"] for s in data]
    assert "CA" in codes


def test_list_committees_endpoint(test_client):
    resp = test_client.get("/api/committees")
    assert resp.status_code == 200
    data = resp.json()
    assert len(data) > 0
    # Each item has id, name, chamber, subcommittees
    for c in data:
        assert "id" in c
        assert "name" in c
        assert "chamber" in c
        assert "subcommittees" in c


def _dated_job(slug: str, posted_days_ago: int | None, first_seen_days_ago: int) -> Job:
    now = datetime.now(timezone.utc)
    return Job(
        slug=slug,
        title=f"Job {slug}",
        source_organization="Senate Press",
        source_system="house-hvaps" if posted_days_ago is None else "senate-webscribble",
        source_job_id=slug,
        source_url=f"https://example.com/{slug}",
        status="open",
        role_kind="operations",
        description_html="<p>x</p>",
        description_text="x",
        search_document=f"Job {slug}",
        posted_at=now - timedelta(days=posted_days_ago) if posted_days_ago is not None else None,
        first_seen_at=now - timedelta(days=first_seen_days_ago),
    )


def test_date_filters_date_undated_jobs_by_when_first_seen(test_client, db_session):
    db_session.add_all([
        _dated_job("posted-recently", 2, 2),
        _dated_job("posted-long-ago", 60, 60),
        _dated_job("undated-recent", None, 3),
        _dated_job("undated-old", None, 45),
    ])
    db_session.commit()

    recent = test_client.get("/api/jobs?posted_since_days=7").json()
    older = test_client.get("/api/jobs?posted_before_days=30").json()

    assert sorted(j["slug"] for j in recent["items"]) == ["posted-recently", "undated-recent"]
    assert sorted(j["slug"] for j in older["items"]) == ["posted-long-ago", "undated-old"]


def _seed_party_signal_jobs(db_session):
    """Jobs whose party comes from a name variant, a staff name or the source."""
    now = datetime.now(timezone.utc)
    rows = [
        ("kim-sa", "Senator Andy Kim", "senate-webscribble"),
        ("finance-dem", "Finance - Democrats", "senate-webscribble"),
        ("foreign-gop", "Foreign Relations - Republicans", "senate-webscribble"),
        ("hasc-dem", "House Armed Services Committee", "house-dems-resumebank"),
        ("cleaver-la", "Rep. Emanuel Cleaver, II", "house-dems-resumebank"),
        ("young-kim-la", "Rep. Young Kim", "house-hvaps"),
        ("sec-senate", "Secretary of the Senate", "senate-webscribble"),
    ]
    for slug, org, system in rows:
        db_session.add(Job(
            slug=slug,
            title="Staff Assistant",
            source_organization=org,
            source_system=system,
            source_job_id=slug,
            source_url=f"https://example.com/{slug}",
            status="open",
            role_kind="operations",
            description_html="",
            description_text="",
            posted_at=now,
        ))
    db_session.commit()


def test_party_filter_uses_name_variants_staff_names_and_source(test_client, db_session):
    _seed_party_signal_jobs(db_session)
    dem = {i["slug"] for i in test_client.get("/api/jobs", params={"party": "D"}).json()["items"]}
    gop = {i["slug"] for i in test_client.get("/api/jobs", params={"party": "R"}).json()["items"]}
    assert dem == {"kim-sa", "finance-dem", "hasc-dem", "cleaver-la"}
    assert gop == {"foreign-gop", "young-kim-la"}


def test_state_and_committee_filters_match_senators(test_client, db_session):
    _seed_party_signal_jobs(db_session)
    nj = {i["slug"] for i in test_client.get("/api/jobs", params={"state": "NJ"}).json()["items"]}
    assert "kim-sa" in nj
    members = {m["name"]: m for m in test_client.get("/api/members").json()}
    assert members["Senator Andy Kim"] == {
        "name": "Senator Andy Kim", "chamber": "senate", "party": "D", "state": "NJ",
    }
    # Spelling variants collapse to one canonical member
    assert "Rep. Emanuel Cleaver" in members
    assert "Rep. Emanuel Cleaver, II" not in members
    assert "Finance - Democrats" not in members


def _slugs(test_client, **params):
    return {i["slug"] for i in test_client.get("/api/jobs", params=params).json()["items"]}


def test_organization_filter_groups_offices(test_client, db_session):
    _seed_party_signal_jobs(db_session)
    assert _slugs(test_client, organization="U.S. Senate") == {
        "kim-sa", "finance-dem", "foreign-gop", "sec-senate",
    }
    assert _slugs(test_client, organization="U.S. House of Representatives") == {
        "hasc-dem", "cleaver-la", "young-kim-la",
    }
    # Old links naming a single office still work
    assert _slugs(test_client, organization="Secretary of the Senate") == {"sec-senate"}
    jobs = test_client.get("/api/jobs").json()["items"]
    assert {j["slug"]: j["organization"] for j in jobs}["finance-dem"] == "U.S. Senate"


def test_member_filter_matches_name_variants(test_client, db_session):
    _seed_party_signal_jobs(db_session)
    assert _slugs(test_client, member="Rep. Emanuel Cleaver") == {"cleaver-la"}
    assert _slugs(test_client, member="Senator Andy Kim") == {"kim-sa"}


def test_committee_filter_includes_committee_staff(test_client, db_session):
    _seed_party_signal_jobs(db_session)
    # Finance staff plus offices of senators on Finance (Andy Kim isn't)
    finance = _slugs(test_client, committee="SSFI")
    assert "finance-dem" in finance
    assert "foreign-gop" not in finance
    armed_services = _slugs(test_client, committee="HSAS")
    assert "hasc-dem" in armed_services


def test_sitemap_jobs_lists_only_jobs_that_are_not_closed(test_client, db_session):
    _seed_jobs(db_session)
    response = test_client.get("/api/sitemap-jobs")
    assert response.status_code == 200
    items = response.json()
    slugs = [item["slug"] for item in items]
    assert slugs == ["loc-201", "senate-101", "senate-102"]
    assert all("updated_at" in item for item in items)


def test_job_detail_includes_first_seen_at(test_client, db_session):
    # HVAPS and CSOD give no posting date; the page falls back to first seen
    seen = datetime(2026, 12, 3, 10, 0, tzinfo=timezone.utc)
    db_session.add(
        Job(
            slug="hvaps-1",
            title="Scheduler",
            source_organization="Rep. Josh Harder",
            source_system="house-hvaps",
            source_job_id="MEM-1-26",
            source_url="https://example.com/hvaps",
            status="open",
            role_kind="operations",
            description_html="<p>Scheduler</p>",
            description_text="Scheduler",
            search_document="Scheduler",
            posted_at=None,
            first_seen_at=seen,
        )
    )
    db_session.commit()
    data = test_client.get("/api/jobs/hvaps-1").json()
    assert data["posted_at"] is None
    assert data["first_seen_at"].startswith("2026-12-03T10:00:00")
    listed = test_client.get("/api/jobs").json()["items"]
    assert [j["first_seen_at"] for j in listed if j["slug"] == "hvaps-1"][0].startswith("2026-12-03")


def test_list_jobs_sorts_undated_jobs_by_when_first_seen(test_client, db_session):
    # Undated listings (HVAPS, CSOD) used to come after every dated one
    db_session.add_all([
        _dated_job("posted-today", 0, 0),
        _dated_job("posted-last-week", 7, 7),
        _dated_job("undated-recent", None, 3),
        _dated_job("undated-old", None, 45),
    ])
    db_session.commit()

    items = test_client.get("/api/jobs").json()["items"]
    assert [j["slug"] for j in items] == [
        "posted-today", "undated-recent", "posted-last-week", "undated-old",
    ]


def _similar_job(slug: str, title: str, office: str, role_kind: str = "operations", **fields) -> Job:
    job = _dated_job(slug, 5, 5)
    job.title = title
    job.source_organization = office
    job.role_kind = role_kind
    for name, value in fields.items():
        setattr(job, name, value)
    return job


def test_similar_jobs_ranks_title_then_party(test_client, db_session):
    db_session.add_all([
        _similar_job("closed", "Staff Assistant", "Senator Andy Kim", status="closed"),
        _similar_job("same-title-other-party", "Staff Assistant", "Senator Ted Cruz"),
        _similar_job("same-title-same-party", "Staff Assistant", "Senator Cory A. Booker"),
        _similar_job("part-of-title", "Press Assistant", "Senator Cory A. Booker", "communications"),
        _similar_job("only-operations", "Electrician", "Senator Andy Kim"),
        _similar_job("unrelated", "Counsel", "Senator Andy Kim", role_kind="legal"),
        _similar_job("also-closed", "Staff Assistant", "Senator Andy Kim", status="closed"),
        _similar_job(
            "past-deadline", "Staff Assistant", "Senator Andy Kim",
            closing_at=datetime.now(timezone.utc) - timedelta(days=2),
        ),
    ])
    db_session.commit()

    response = test_client.get("/api/jobs/closed/similar")
    assert response.status_code == 200
    assert [j["slug"] for j in response.json()] == [
        "same-title-same-party", "same-title-other-party", "part-of-title",
    ]
    assert response.json()[0]["organization"] == "U.S. Senate"


def test_similar_jobs_keeps_jobs_closing_today(test_client, db_session):
    midnight = datetime.now(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0)
    db_session.add_all([
        _similar_job("closed", "Press Internship", "Senator Andy Kim", status="closed"),
        _similar_job("closes-today", "Press Interns", "Senator Andy Kim", "communications", closing_at=midnight),
    ])
    db_session.commit()
    items = test_client.get("/api/jobs/closed/similar").json()
    assert [j["slug"] for j in items] == ["closes-today"]


def test_similar_jobs_returns_at_most_four(test_client, db_session):
    db_session.add(_similar_job("closed", "Scheduler", "Senator Andy Kim", status="closed"))
    db_session.add_all([_similar_job(f"s{i}", f"Scheduler {i}", "Senator Andy Kim") for i in range(6)])
    db_session.commit()
    assert len(test_client.get("/api/jobs/closed/similar").json()) == 4


def test_similar_jobs_matches_internships_only_with_internships(test_client, db_session):
    db_session.add_all([
        _similar_job("closed", "Legislative Internship", "Senator Andy Kim", "policy", status="closed"),
        _similar_job("aide", "Legislative Aide", "Senator Andy Kim", "policy"),
        _similar_job("intern", "Spring 2027 Interns", "Senator Cory A. Booker"),
    ])
    db_session.commit()
    items = test_client.get("/api/jobs/closed/similar").json()
    assert [j["slug"] for j in items] == ["intern"]


def test_similar_jobs_lists_a_repeated_posting_once(test_client, db_session):
    db_session.add_all([
        _similar_job("closed", "Scheduler", "Senator Andy Kim", status="closed"),
        _similar_job("first", "Scheduler", "Senator Cory A. Booker"),
        _similar_job("repeat", "Scheduler", "Senator Cory A. Booker"),
    ])
    db_session.commit()
    assert len(test_client.get("/api/jobs/closed/similar").json()) == 1


def test_similar_jobs_unknown_slug_is_404(test_client, db_session):
    assert test_client.get("/api/jobs/nope/similar").status_code == 404


def test_misspelled_search_returns_corrected_results(test_client, db_session):
    _seed_jobs(db_session)
    data = test_client.get("/api/jobs", params={"q": "enginere"}).json()
    assert data["corrected_query"] == "engineer"
    assert [j["slug"] for j in data["items"]] == ["senate-101"]


def test_search_reports_no_correction_when_it_has_none(test_client, db_session):
    _seed_jobs(db_session)
    assert test_client.get("/api/jobs", params={"q": "engineer"}).json()["corrected_query"] is None
    # Spelled right, but the filters leave nothing; and a fix that the filters leave empty
    for q in ("engineer", "enginere"):
        data = test_client.get("/api/jobs", params={"q": q, "role_kind": "legal"}).json()
        assert (data["total"], data["corrected_query"]) == (0, None)


def test_job_detail_removes_unsafe_html(test_client, db_session):
    _seed_jobs(db_session)
    job = db_session.query(Job).filter_by(slug="senate-closed").one()
    job.description_html = (
        '<p style="color:red" onclick="steal()">Duties<script>steal()</script></p>'
        '<ul><li><strong>Writing</strong></li></ul>'
        '<a href="javascript:steal()">Apply</a> <a href="mailto:jobs@example.com">Email</a>'
    )
    db_session.commit()
    html = test_client.get("/api/jobs/senate-closed").json()["description_html"]
    assert "steal" not in html and "style" not in html
    assert "<p>Duties</p><ul><li><strong>Writing</strong></li></ul>" in html
    assert 'href="mailto:jobs@example.com"' in html


def test_filters_find_members_elect_under_every_title(test_client, db_session):
    _seed_jobs(db_session)
    titles = {"elect-1": "Congressman-elect Eric Jones", "elect-2": "Rep.-elect Eric Jones", "elect-3": "Representative-elect Eric Jones"}
    for slug, employer in titles.items():
        job = db_session.query(Job).filter_by(slug="senate-101").one()
        db_session.add(
            Job(
                slug=slug,
                title="Scheduler",
                source_organization=employer,
                source_system="house-hvaps",
                source_job_id=slug,
                source_url="https://example.com",
                status="open",
                role_kind="operations",
                posted_at=job.posted_at,
            )
        )
    db_session.commit()
    members = [m for m in test_client.get("/api/members").json() if "Jones" in m["name"]]
    assert members == [{"name": "Rep. Eric Jones", "chamber": "house", "party": "D", "state": "CA"}]
    for params in ({"member": "Rep. Eric Jones"}, {"state": "CA"}, {"party": "D"}):
        found = {j["slug"] for j in test_client.get("/api/jobs", params=params).json()["items"]}
        assert titles.keys() <= found, params
