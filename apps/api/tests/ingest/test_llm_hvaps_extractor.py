import json
from datetime import datetime, timezone
from unittest.mock import patch

import httpx

from app.ingest.hvaps_pdf_parser import GENERIC_ORGANIZATION, UNKNOWN_TITLE
from app.ingest.llm_hvaps_extractor import HvapsLlmResult, extract_title_and_office_with_llm
from app.ingest.upsert_jobs import upsert_jobs
from app.models.jobs import Job
from app.schemas.ingest import SourceJob

POST = "app.ingest.llm_salary_extractor.httpx.post"


def _mock_response(payload: dict | str, status_code: int = 200) -> httpx.Response:
    content = payload if isinstance(payload, str) else json.dumps(payload)
    return httpx.Response(
        status_code=status_code,
        json={"choices": [{"message": {"content": content}}]},
        request=httpx.Request("POST", "https://openrouter.ai/api/v1/chat/completions"),
    )


def _ask(listing: str, payload: dict | str) -> HvapsLlmResult | None:
    with patch(POST, return_value=_mock_response(payload)):
        return extract_title_and_office_with_llm(listing, api_key="test-key")


# --- What the model's answer is checked against -------------------------------


def test_member_is_resolved_to_the_canonical_name():
    listing = "MEM-1\nCongressman Harder's team seeks a Communications Director in Washington."
    result = _ask(
        listing,
        {"title": "Communications Director", "office_kind": "member", "office_name": "Josh Harder", "party": "D"},
    )
    assert result == HvapsLlmResult(title="Communications Director", organization="Rep. Josh Harder")


def test_member_elect_must_be_named_in_the_listing():
    listing = "MEM-1\nIncoming Congressman Adrian Boafo's office seeks a Digital Director."
    named = _ask(listing, {"title": None, "office_kind": "member_elect", "office_name": "Adrian Boafo"})
    assert named == HvapsLlmResult(title=None, organization="Rep. Adrian Boafo")

    invented = _ask(listing, {"title": None, "office_kind": "member_elect", "office_name": "Jordan Smith"})
    assert invented is None


def test_member_elect_not_on_the_member_list_keeps_the_listings_name():
    listing = "MEM-1\nIncoming Congresswoman Jane Roeville seeks a Scheduler."
    result = _ask(listing, {"title": None, "office_kind": "member_elect", "office_name": "Jane Roeville"})
    assert result == HvapsLlmResult(title=None, organization="Rep.-elect Jane Roeville")


def test_committee_must_be_a_known_committee():
    listing = "MEM-1\nThe Energy and Commerce Democrats are hiring a Law Clerk for the full Committee."
    result = _ask(
        listing,
        {"title": "Law Clerk", "office_kind": "committee", "office_name": "Energy and Commerce", "party": "D"},
    )
    assert result == HvapsLlmResult(
        title="Law Clerk", organization="House Energy and Commerce Committee - Democrats"
    )

    unknown = _ask(listing, {"title": None, "office_kind": "committee", "office_name": "Space Lasers"})
    assert unknown is None


def test_joint_committee_takes_no_party():
    listing = "MEM-1\nThe Joint Committee on Taxation seeks an administrative professional."
    result = _ask(
        listing,
        {"title": None, "office_kind": "committee", "office_name": "Joint Committee on Taxation", "party": "D"},
    )
    assert result == HvapsLlmResult(title=None, organization="Joint Committee on Taxation")


def test_title_words_must_appear_in_the_listing():
    listing = "MEM-1\nThe office seeks a Press/Digital Assistant to support the communications team."
    kept = _ask(listing, {"title": "Press/Digital Assistant", "office_kind": "anonymous", "office_name": None})
    assert kept == HvapsLlmResult(title="Press/Digital Assistant", organization=None)

    invented = _ask(listing, {"title": "Chief of Staff", "office_kind": "anonymous", "office_name": None})
    assert invented is None


def test_other_offices_must_be_named_in_the_listing():
    listing = "MEM-1\nThe New Democrat Coalition is hiring a Press Secretary."
    result = _ask(listing, {"title": "Press Secretary", "office_kind": "other", "office_name": "New Democrat Coalition"})
    assert result == HvapsLlmResult(title="Press Secretary", organization="New Democrat Coalition")

    invented = _ask(listing, {"title": None, "office_kind": "other", "office_name": "Blue Dog Coalition"})
    assert invented is None


def test_code_fenced_json_is_accepted():
    listing = "MEM-1\nThe office seeks a Scheduler."
    fenced = '```json\n{"title": "Scheduler", "office_kind": "anonymous", "office_name": null}\n```'
    assert _ask(listing, fenced) == HvapsLlmResult(title="Scheduler", organization=None)


def test_sitting_member_must_be_named_in_the_listing():
    listing = "MEM-1\nA Democratic Member of Congress from California seeks a Legislative Assistant."
    guessed = _ask(
        listing,
        {"title": "Legislative Assistant", "office_kind": "member", "office_name": "Josh Harder", "party": "D"},
    )
    assert guessed == HvapsLlmResult(title="Legislative Assistant", organization=None)


def test_honorifics_are_stripped_from_names():
    listing = "MEM-1\nCongressman Harder's team seeks a Scheduler."
    result = _ask(listing, {"title": "Scheduler", "office_kind": "member", "office_name": "Representative Josh Harder"})
    assert result == HvapsLlmResult(title="Scheduler", organization="Rep. Josh Harder")

    elect = "MEM-1\nIncoming Congressman Adrian Boafo seeks a Scheduler."
    result = _ask(elect, {"title": None, "office_kind": "member_elect", "office_name": "Rep.-elect Adrian Boafo"})
    assert result == HvapsLlmResult(title=None, organization="Rep. Adrian Boafo")


def test_committee_and_party_must_be_in_the_listing():
    anonymous = "MEM-1\nA Democratic Member of Congress from California seeks a Legislative Assistant."
    for name in ("Ways and Means", "Taxation"):
        assert _ask(anonymous, {"title": None, "office_kind": "committee", "office_name": name, "party": "R"}) is None

    no_party = "MEM-1\nThe Ways and Means Committee seeks a Tax Counsel."
    result = _ask(no_party, {"title": None, "office_kind": "committee", "office_name": "Ways and Means", "party": "R"})
    assert result == HvapsLlmResult(title=None, organization="House Ways and Means Committee")


def test_member_office_serving_on_a_committee_is_not_committee_staff():
    listing = "MEM-1\nA Member who serves on the Energy and Commerce Committee seeks a Legislative Assistant."
    result = _ask(
        listing,
        {"title": None, "office_kind": "committee", "office_name": "Energy and Commerce", "party": "D"},
    )
    assert result is None


def test_generic_office_names_are_rejected():
    listing = "MEM-1\nA Democratic Member of Congress from California seeks a Legislative Assistant."
    for kind, name in (("other", "Democratic Member"), ("other", "Congress"), ("member_elect", "California")):
        assert _ask(listing, {"title": None, "office_kind": kind, "office_name": name}) is None


def test_missing_content_returns_none():
    listing = "MEM-1\nThe office seeks a Scheduler."
    reply = httpx.Response(
        200,
        json={"choices": [{"message": {"content": None}}]},
        request=httpx.Request("POST", "https://openrouter.ai/api/v1/chat/completions"),
    )
    with patch(POST, return_value=reply):
        assert extract_title_and_office_with_llm(listing, api_key="test-key") is None
    error = httpx.Response(
        200,
        json={"error": {"message": "provider error"}},
        request=httpx.Request("POST", "https://openrouter.ai/api/v1/chat/completions"),
    )
    with patch(POST, return_value=error):
        assert extract_title_and_office_with_llm(listing, api_key="test-key") is None


def test_rejected_schema_is_retried_without_it():
    listing = "MEM-1\nThe office seeks a Scheduler."
    rejected = httpx.Response(
        400, json={"error": {"message": "bad schema"}},
        request=httpx.Request("POST", "https://openrouter.ai/api/v1/chat/completions"),
    )
    ok = _mock_response({"title": "Scheduler", "office_kind": "anonymous", "office_name": None, "party": None})
    with patch(POST, side_effect=[rejected, ok]) as post:
        result = extract_title_and_office_with_llm(listing, api_key="test-key")
    assert result == HvapsLlmResult(title="Scheduler", organization=None)
    assert "response_format" in post.call_args_list[0].kwargs["json"]
    assert "response_format" not in post.call_args_list[1].kwargs["json"]


def test_request_uses_gpt_terra_with_a_schema_and_high_effort():
    listing = "MEM-1\nThe office seeks a Scheduler."
    reply = _mock_response({"title": "Scheduler", "office_kind": "anonymous", "office_name": None, "party": None})
    with patch(POST, return_value=reply) as post:
        extract_title_and_office_with_llm(listing, api_key="test-key")
    body = post.call_args.kwargs["json"]
    assert body["model"] == "openai/gpt-6.1-terra"
    assert body["response_format"]["type"] == "json_schema"
    assert body["reasoning"] == {"effort": "high", "exclude": True}
    assert body["max_tokens"] >= 4000
    assert "temperature" not in body  # GPT-6.1 Terra takes none


def test_failures_return_none():
    listing = "MEM-1\nThe office seeks a Scheduler."
    assert _ask(listing, "not json") is None
    assert _ask(listing, "[1, 2]") is None
    with patch(POST, side_effect=httpx.ConnectError("down")):
        assert extract_title_and_office_with_llm(listing, api_key="test-key") is None
    with patch(POST, return_value=_mock_response({}, status_code=500)):
        assert extract_title_and_office_with_llm(listing, api_key="test-key") is None


def test_no_api_key_skips_the_call(monkeypatch):
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    with patch(POST) as post:
        assert extract_title_and_office_with_llm("MEM-1\ntext") is None
    post.assert_not_called()


# --- When upsert asks the model -----------------------------------------------


def _hvaps_job(**overrides) -> SourceJob:
    defaults = dict(
        source_system="house-hvaps",
        source_organization=GENERIC_ORGANIZATION,
        source_job_id="MEM-900-26",
        source_url="https://example.com/hvaps.pdf",
        title=UNKNOWN_TITLE,
        description_html="<p>listing</p>",
        description_text="MEM-900-26\nThe E&C Democrats seek a Law Clerk.",
        raw_payload={"source_job_id": "MEM-900-26"},
        salary_min=60000,
        salary_max=60000,
        salary_period="yearly",
    )
    defaults.update(overrides)
    return SourceJob(**defaults)


LLM = "app.ingest.upsert_jobs.extract_title_and_office_with_llm"


def test_new_listing_with_fallbacks_asks_the_model(db_session):
    found = HvapsLlmResult(title="Law Clerk", organization="House Energy and Commerce Committee - Democrats")
    with patch(LLM, return_value=found) as llm:
        result = upsert_jobs(db_session, [_hvaps_job()], datetime.now(timezone.utc))
    llm.assert_called_once()
    assert result.created == 1
    job = db_session.query(Job).one()
    assert job.title == "Law Clerk"
    assert job.source_organization == "House Energy and Commerce Committee - Democrats"


def test_parsed_listing_skips_the_model(db_session):
    src = _hvaps_job(title="Law Clerk", source_organization="Rep. Josh Harder")
    with patch(LLM) as llm:
        upsert_jobs(db_session, [src], datetime.now(timezone.utc))
    llm.assert_not_called()


def test_model_answer_survives_the_next_ingest(db_session):
    """The next day's parse falls back again; the listing keeps the model's answer."""
    now = datetime.now(timezone.utc)
    found = HvapsLlmResult(title="Law Clerk", organization="House Energy and Commerce Committee - Democrats")
    with patch(LLM, return_value=found):
        upsert_jobs(db_session, [_hvaps_job()], now)

    with patch(LLM) as llm:
        result = upsert_jobs(db_session, [_hvaps_job()], now)
    llm.assert_not_called()
    assert result.unchanged == 1
    job = db_session.query(Job).one()
    assert job.title == "Law Clerk"
    assert job.source_organization == "House Energy and Commerce Committee - Democrats"


def test_model_failure_keeps_the_parser_fallbacks(db_session):
    with patch(LLM, return_value=None):
        upsert_jobs(db_session, [_hvaps_job()], datetime.now(timezone.utc))
    job = db_session.query(Job).one()
    assert job.title == UNKNOWN_TITLE
    assert job.source_organization == GENERIC_ORGANIZATION


def test_partial_answer_fills_only_what_fell_back(db_session):
    src = _hvaps_job(title="Scheduler")
    found = HvapsLlmResult(title="Something Else", organization="Rep. Josh Harder")
    with patch(LLM, return_value=found):
        upsert_jobs(db_session, [src], datetime.now(timezone.utc))
    job = db_session.query(Job).one()
    assert job.title == "Scheduler"
    assert job.source_organization == "Rep. Josh Harder"


def test_same_listing_twice_in_one_run_asks_once(db_session):
    # The adapter re-reads recent bulletins, so a listing can repeat in one run
    jobs = [_hvaps_job(), _hvaps_job(source_job_id="MEM-900-26b", raw_payload={})]
    with patch(LLM, return_value=None) as llm:
        upsert_jobs(db_session, jobs, datetime.now(timezone.utc))
    llm.assert_called_once()


# --- Answers that must be rejected, and phrasings that must still work --------

_ANON = "MEM-1\nA Democratic Member of Congress from California seeks a Legislative Director."
_SMITH = "MEM-1\nCongressman Smith seeks a Legislative Assistant."

_REJECTED = [
    (_ANON, "member", "Democratic Member from California"),
    (_ANON, "other", "Democratic Member of Congress from California"),
    ("MEM-1\nThe Texas delegation seeks a Scheduler.", "other", "Texas delegation"),
    (_ANON, "member", "Josh Harder"),
    # A last name several members share, with no first name in the listing
    (_SMITH, "member", "Adam Smith"),
    (_SMITH, "member", "Jason Smith"),
    ("MEM-1\nA Member seeks an LA to cover Johnson & Johnson and health.", "member", "Mike Johnson"),
    ("MEM-1\nCommittee assignments: Energy and Commerce. Seeks an LA.", "committee", "Energy and Commerce"),
    ("MEM-1\nA Congressman on the House Armed Services Committee seeks an MLA.", "committee", "Armed Services"),
    ("MEM-1\nA Ranking Member on the Ways and Means Committee seeks staff.", "committee", "Ways and Means"),
    (
        "MEM-1\nAn office that serves on the T&I, Natural Resources, and Energy and Commerce "
        "Committees seeks an LA.",
        "committee",
        "Energy and Commerce",
    ),
    ("MEM-1\nA Member seeks an LA to handle appropriations requests and judiciary issues.", "committee", "Appropriations"),
    ("MEM-1\nA Member seeks an LA; must know House Rules and the budget.", "committee", "Rules"),
    ("MEM-1\nIncoming member from North Carolina seeks a Chief of Staff.", "member_elect", "North Carolina"),
    ("MEM-1\nThe Office of Congressman Smith seeks a Scheduler.", "other", "Office of Congressman Smith"),
    # Fourth review: member-office phrasings, descriptions, partial titles
    ("MEM-1\nA Democratic Energy and Commerce Committee Member seeks a Staff Assistant.", "committee", "Energy and Commerce"),
    ("MEM-1\nA Republican on the House Financial Services Committee seeks an LA.", "committee", "Financial Services"),
    (
        "MEM-1\nSenior Republican Member Serving On The Armed Services Committee Seeks Defense Fellow.",
        "committee",
        "Armed Services",
    ),
    ("MEM-1\nA progressive office seeks an LA.", "other", "A progressive office"),
    ("MEM-1\nA Freedom Caucus office seeks an LA.", "other", "Freedom Caucus"),
    ("MEM-1\nA Hispanic Caucus member office seeks an LA.", "other", "Hispanic Caucus"),
    ("MEM-1\nThe office of Josh Harder seeks an LA.", "other", "Office of Josh Harder"),
    ("MEM-1\nThe office supporting Jim Jordan seeks an LA.", "member", "Jim Jordan"),
    # A leader's or chair's office is not their personal office
    ("MEM-1\nThe Office of Speaker Mike Johnson seeks a Floor Assistant.", "member", "Mike Johnson"),
    ("MEM-1\nThe Office of Democratic Leader Hakeem Jeffries seeks a Floor Assistant.", "member", "Hakeem Jeffries"),
    ("MEM-1\nWhip Steve Scalise seeks a Floor Assistant.", "member", "Steve Scalise"),
    ("MEM-1\nChairman Jim Jordan seeks an experienced Counsel.", "member", "Jim Jordan"),
    (
        "MEM-1\nThe office of Congressman Jim Jordan, newly elected Judiciary chairman, seeks an LA.",
        "member_elect",
        "Jim Jordan",
    ),
    ("MEM-1\nAn incoming freshman seeks an LA.", "member_elect", "Incoming Freshman"),
    # A committee mentioned only as a topic, outside the hiring sentence
    (
        "MEM-1\nA Democratic Member of Congress seeks a Legislative Assistant. Experience with issues "
        "before the Energy and Commerce Committee is preferred.",
        "committee",
        "Energy and Commerce",
    ),
    # A caucus or chair the office is only connected to
    ("MEM-1\nA Republican Member of the Problem Solvers Caucus seeks an LA.", "other", "Problem Solvers Caucus"),
    (
        "MEM-1\nA Democratic office active in the Congressional Progressive Caucus seeks a Scheduler.",
        "other",
        "Congressional Progressive Caucus",
    ),
    ("MEM-1\nA Republican Member serving under Chairman Jordan on Judiciary seeks a Counsel.", "member", "Jim Jordan"),
    ("MEM-1\nA Member seeks press conference logistics help.", "other", "House Republican Conference"),
    # Part of a member's office, and a contact person
    ("MEM-1\nA Member's District Office seeks a Caseworker.", "other", "District Office"),
    ("MEM-1\nA Member seeks a Scheduler. Send resumes to Jane Doe.", "member_elect", "Jane Doe"),
    # A committee's chair or ranking member hiring: not their personal office
    (
        "MEM-1\nRanking Member Robert Garcia of the House Committee on Oversight seeks a Counsel.",
        "member",
        "Robert Garcia",
    ),
]

_ACCEPTED = [
    ("MEM-1\nRep. Henry C. Johnson seeks a Legislative Assistant.", "member", "Hank Johnson", None, "Rep. Henry C. Johnson"),
    ("MEM-1\nThe office of Representative Mike Johnson seeks an LC.", "member", "Mike Johnson", None, "Rep. Mike Johnson"),
    (
        "MEM-1\nThe House Committee on Ways and Means Republican staff seeks a Tax Counsel.",
        "committee", "Ways and Means", "R", "House Ways and Means Committee - Republicans",
    ),
    ("MEM-1\nThe House Rules Committee seeks a Staff Assistant.", "committee", "Rules", None, "House Rules Committee"),
    (
        "MEM-1\nThe Committee on Appropriations, Subcommittee on Defense, seeks a clerk.",
        "committee", "Appropriations", None, "House Appropriations Committee",
    ),
    ("MEM-1\nThe Office of the Speaker seeks a Floor Assistant.", "other", "Office of the Speaker", None, "Office of the Speaker"),
    # A heading run into the hiring sentence
    (
        "MEM-1\nPress Assistant\nThe Energy and Commerce Committee Democratic Staff is hiring a Press Assistant.",
        "committee", "Energy and Commerce", "D", "House Energy and Commerce Committee - Democrats",
    ),
    (
        "MEM-1\nSUMMARY: Congressman Jake Auchincloss (D-MA) seeks a Communications Professional.",
        "member", "Jake Auchincloss", "D", "Rep. Jake Auchincloss",
    ),
    (
        "MEM-1\nThe Subcommittee on Health of the Energy and Commerce Committee seeks a Counsel.",
        "committee", "Energy and Commerce", None, "House Energy and Commerce Committee",
    ),
    ("MEM-1\nThe Committee on Ethics has an opening for a Staff Assistant.", "committee", "Ethics", None, "House Ethics Committee"),
]


def test_titles_come_from_right_after_the_hiring_verb():
    listing = "MEM-1\nA Member seeks an organized, detail-oriented Staff Assistant who reports to the Chief of Staff."
    assert _ask(listing, {"title": "Staff Assistant", "office_kind": "anonymous", "office_name": None}) == HvapsLlmResult(
        title="Staff Assistant", organization=None
    )
    assert _ask(listing, {"title": "Chief of Staff", "office_kind": "anonymous", "office_name": None}) is None
    deputy = "MEM-1\nThe office seeks a Deputy Chief of Staff."
    for partial in ("Chief of Staff", "Deputy Chief", "Staff"):
        assert _ask(deputy, {"title": partial, "office_kind": "anonymous", "office_name": None}) is None
    whole = _ask(deputy, {"title": "Deputy Chief of Staff", "office_kind": "anonymous", "office_name": None})
    assert whole == HvapsLlmResult(title="Deputy Chief of Staff", organization=None)
    interns = "MEM-1\nCongresswoman Dina Titus (NV-01) seeks highly motivated Legislative Interns in her D.C.\noffice."
    assert _ask(interns, {"title": "Legislative Intern", "office_kind": "anonymous", "office_name": None}) == HvapsLlmResult(
        title="Legislative Intern", organization=None
    )


def test_guessed_or_vague_offices_are_rejected():
    for listing, kind, name in _REJECTED:
        answer = {"title": None, "office_kind": kind, "office_name": name, "party": "D"}
        assert _ask(listing, answer) is None, (kind, name)


def test_offices_the_listing_names_are_accepted():
    for listing, kind, name, party, expected in _ACCEPTED:
        answer = {"title": None, "office_kind": kind, "office_name": name, "party": party}
        assert _ask(listing, answer) == HvapsLlmResult(title=None, organization=expected), (kind, name)
