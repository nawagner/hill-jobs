import importlib.util
from pathlib import Path

import pytest

_SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "generate_member_data.py"
_spec = importlib.util.spec_from_file_location("generate_member_data", _SCRIPT)
generate = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(generate)


def _clerk_member(bioguide: str, first: str, last: str, party: str, state: str) -> str:
    return f"""<member><member-info>
        <bioguideID>{bioguide}</bioguideID><lastname>{last}</lastname><firstname>{first}</firstname>
        <middlename/><official-name>{f"{first} {last}".strip()}</official-name><party>{party}</party>
        <state postal-code="{state}"><state-fullname/></state>
    </member-info></member>"""


_CLERK_XML = "<MemberData><members>{}</members></MemberData>".format(
    _clerk_member("A000001", "Ann", "Returning", "D", "OH")
    + _clerk_member("B000002", "Ben", "García", "R", "TX")
    + _clerk_member("", "", "", "", "NY")  # vacant
)


def test_members_elect_are_the_ones_not_listed_yet():
    elect = generate.build_members_elect([{"id": "A000001"}], _CLERK_XML)
    house = [m for m in elect if m["chamber"] == "house"]
    assert [(m["id"], m["official_full"], m["party"], m["state"]) for m in house] == [
        ("B000002", "Ben García", "R", "TX")
    ]
    senators = [m for m in elect if m["chamber"] == "senate"]
    assert len(senators) == len(generate.SENATORS_ELECT)
    assert {m["party"] for m in senators} <= {"D", "R", "I"}


@pytest.mark.parametrize("start, expected", [("2025-01-03", False), ("2026-12-15", False), ("2027-01-03", True)])
def test_members_elect_are_skipped_once_the_new_congress_is_listed(start, expected):
    legislators = [{"terms": [{"start": "2023-01-03"}]}, {"terms": [{"start": "2021-01-03"}, {"start": start}]}]
    assert generate.lists_new_congress(legislators) is expected
