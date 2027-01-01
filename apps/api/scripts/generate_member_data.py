"""Regenerate the member and committee tables from unitedstates/congress-legislators.

Writes app/data/member_data.py (every current senator and representative, with
chamber, party, state and committee assignments) and app/data/member_committees.py
(committee and subcommittee names). Rerun it when members change, e.g. after a
special election or the start of a new Congress:

    cd apps/api && uv run --with pyyaml python scripts/generate_member_data.py

Members-elect open offices and hire weeks before they are sworn in, and before
congress-legislators lists them. Until it lists the new Congress, this adds them
from the House Clerk's list and SENATORS_ELECT below. After that it skips both,
and members who left drop out. For the next Congress, update
NEW_CONGRESS_START, CLERK_ELECT_URL and SENATORS_ELECT.

Pass --from-dir DIR to read the files from disk instead of downloading.
"""

import argparse
import pathlib
import sys
import xml.etree.ElementTree as ET

import httpx
import yaml

BASE_URL = "https://unitedstates.github.io/congress-legislators/"
FILES = (
    "legislators-current.yaml",
    "committees-current.yaml",
    "committee-membership-current.yaml",
)
NEW_CONGRESS_START = "2027-01-03"
CLERK_ELECT_URL = "https://clerk.house.gov/xml/lists/unofficial-120-member-elect-data.xml"
# (first, last, party, state). The Senate publishes no list before the oath, so
# these are the 17 that CBS News (November 19, 2026) and Wikipedia's "List of new
# members of the 120th United States Congress" (January 1, 2027) both give.
SENATORS_ELECT = (
    ("Kurt", "Alme", "R", "MT"),
    ("Annie", "Andrews", "D", "SC"),
    ("Andy", "Barr", "R", "KY"),
    ("Scott", "Colom", "D", "MS"),
    ("Roy", "Cooper", "D", "NC"),
    ("Abdul", "El-Sayed", "D", "MI"),
    ("Peggy", "Flanagan", "D", "MN"),
    ("Harriet", "Hageman", "R", "WY"),
    ("Adam", "Hamilton", "D", "KS"),
    ("Troy", "Jackson", "D", "ME"),
    ("Julia", "Letlow", "R", "LA"),
    ("Barry", "Moore", "R", "AL"),
    ("Chris", "Pappas", "D", "NH"),
    ("Mary", "Peltola", "D", "AK"),
    ("Juliana", "Stratton", "D", "IL"),
    ("James", "Talarico", "D", "TX"),
    ("Josh", "Turek", "D", "IA"),
)
PARTY_CODES = {"Democrat": "D", "Republican": "R", "Independent": "I"}
DATA_DIR = pathlib.Path(__file__).resolve().parent.parent / "app" / "data"


def read(url: str, from_dir: pathlib.Path | None) -> str:
    if from_dir:
        return (from_dir / url.rsplit("/", 1)[1]).read_text()
    resp = httpx.get(url, timeout=60, follow_redirects=True)
    resp.raise_for_status()
    return resp.text


def load(name: str, from_dir: pathlib.Path | None):
    return yaml.safe_load(read(BASE_URL + name, from_dir))


def build_committees(committees: list[dict]) -> dict[str, dict]:
    result: dict[str, dict] = {}
    for c in committees:
        cid = c["thomas_id"]
        result[cid] = {"name": c["name"], "chamber": c["type"], "parent": None}
        for sub in c.get("subcommittees", []):
            result[cid + sub["thomas_id"]] = {
                "name": sub["name"],
                "chamber": c["type"],
                "parent": cid,
            }
    return result


def build_members(legislators: list[dict], membership: dict[str, list[dict]]) -> list[dict]:
    committees_by_member: dict[str, list[str]] = {}
    for cid, roster in membership.items():
        for m in roster:
            committees_by_member.setdefault(m["bioguide"], []).append(cid)

    members = []
    for leg in legislators:
        term = leg["terms"][-1]
        name = leg["name"]
        bioguide = leg["id"]["bioguide"]
        members.append({
            "id": bioguide,
            "chamber": "senate" if term["type"] == "sen" else "house",
            "official_full": name.get("official_full") or f"{name['first']} {name['last']}",
            "first": name["first"],
            "middle": name.get("middle"),
            "nickname": name.get("nickname"),
            "last": name["last"],
            "party": PARTY_CODES[term["party"]],
            "state": term["state"],
            "committees": sorted(committees_by_member.get(bioguide, [])),
        })
    return members


def lists_new_congress(legislators: list[dict]) -> bool:
    """congress-legislators has moved on to the Congress that NEW_CONGRESS_START begins."""
    return any(leg["terms"][-1]["start"] >= NEW_CONGRESS_START for leg in legislators)


def build_members_elect(members: list[dict], clerk_xml: str) -> list[dict]:
    """Members of the new Congress who aren't in members, in the same form."""
    known = {m["id"] for m in members}
    elect = []
    for info in ET.fromstring(clerk_xml).iter("member-info"):
        field = {child.tag: (child.text or "").strip() for child in info}
        # A vacant seat has no name or ID
        if not field["bioguideID"] or field["bioguideID"] in known:
            continue
        elect.append({
            "id": field["bioguideID"],
            "chamber": "house",
            "official_full": field["official-name"],
            "first": field["firstname"],
            "middle": field["middlename"] or None,
            "nickname": None,
            "last": field["lastname"],
            "party": field["party"],
            "state": info.find("state").attrib["postal-code"],
            "committees": [],
        })
    for first, last, party, state in SENATORS_ELECT:
        elect.append({
            # Their own ID even if they are in the House now: it's a different office
            "id": f"{state}-{last}",
            "chamber": "senate",
            "official_full": f"{first} {last}",
            "first": first,
            "middle": None,
            "nickname": None,
            "last": last,
            "party": party,
            "state": state,
            "committees": [],
        })
    return elect


def write_members(members: list[dict]) -> None:
    members = sorted(members, key=lambda m: (m["chamber"] != "senate", m["last"], m["first"]))
    lines = [
        "# Generated by scripts/generate_member_data.py from unitedstates/congress-legislators.",
        "# Members-elect it doesn't list yet are from the House Clerk and the script's SENATORS_ELECT.",
        "# Do not edit by hand; rerun the script instead.",
        "",
        "MEMBERS: list[dict] = [",
    ]
    for m in members:
        lines.append(f"    {m!r},")
    lines.append("]")
    (DATA_DIR / "member_data.py").write_text("\n".join(lines) + "\n")


def write_committees(committees: dict[str, dict]) -> None:
    lines = [
        "# Committee and subcommittee names, keyed by Congress.gov (THOMAS) code.",
        "# Generated by scripts/generate_member_data.py from unitedstates/congress-legislators.",
        "# Do not edit by hand; rerun the script instead.",
        "",
        "COMMITTEES: dict[str, dict] = {",
    ]
    order = sorted(committees, key=lambda k: (committees[k]["parent"] is not None, k))
    for cid in order:
        lines.append(f"    {cid!r}: {committees[cid]!r},")
    lines.append("}")
    (DATA_DIR / "member_committees.py").write_text("\n".join(lines) + "\n")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--from-dir", type=pathlib.Path)
    args = parser.parse_args()

    legislators, committees, membership = (load(f, args.from_dir) for f in FILES)
    members = build_members(legislators, membership)
    elect = []
    if not lists_new_congress(legislators):
        elect = build_members_elect(members, read(CLERK_ELECT_URL, args.from_dir))
    write_members(members + elect)
    write_committees(build_committees(committees))
    print(f"Wrote {len(members)} members, {len(elect)} members-elect and committees to {DATA_DIR}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
