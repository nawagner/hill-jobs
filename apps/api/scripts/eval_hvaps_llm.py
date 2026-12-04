"""Measure the HVAPS title/office LLM fallback on the real listings in the test fixtures.

Each fixture listing has the title and office a person checked. This sends every
listing to the model (as if the parser had fallen back on both), keeps only what
passes the checks in llm_hvaps_extractor.py, and counts how often an accepted
answer is right, wrong, or missing. A wrong office matters most: it is shown on
the site and can get a real listing skipped as a cross-source duplicate.

Needs OPENROUTER_API_KEY (for example `railway run --service ingest-cron ...`).
Costs about a cent a listing with the default model.

    uv run python scripts/eval_hvaps_llm.py [--limit N] [--model openai/gpt-6.1-terra]
"""

import argparse
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.data.members import find_member  # noqa: E402
from app.ingest import llm_hvaps_extractor  # noqa: E402
from app.ingest.hvaps_pdf_parser import GENERIC_ORGANIZATION, UNKNOWN_TITLE  # noqa: E402

FIXTURES = Path(__file__).resolve().parents[1] / "tests" / "fixtures" / "hvaps"


def _same_title(got: str, expected: str) -> bool:
    """The same title, allowing the term the parser adds ("Spring 2027 ...") and a plural."""
    term = r"(?:(?:spring|summer|fall|winter)\s+\d{4}\s+)?"
    return re.fullmatch(term + re.escape(got.lower().rstrip("s")) + r"s?", expected.lower()) is not None


def _same_office(got: str, expected: str) -> bool:
    if got == expected:
        return True
    got_member, expected_member = find_member(got), find_member(expected)
    if got_member and expected_member:
        return got_member.id == expected_member.id
    # The model's committee may lack the parser's " - Democrats" suffix
    return expected.startswith(got) and expected[len(got) :] in (" - Democrats", " - Republicans")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--limit", type=int, default=None, help="only the first N listings")
    parser.add_argument("--model", default=llm_hvaps_extractor.MODEL)
    args = parser.parse_args()
    llm_hvaps_extractor.MODEL = args.model

    listings = []
    for path in sorted(FIXTURES.glob("*.json")):
        listings.extend(json.loads(path.read_text()))
    listings = listings[: args.limit]

    counts = {"title right": 0, "title wrong": 0, "title none": 0, "office right": 0, "office wrong": 0, "office none": 0, "office unchecked": 0}
    wrong: list[str] = []
    for i, item in enumerate(listings, 1):
        expected_title = item.get("expected_title", UNKNOWN_TITLE)
        expected_office = item.get("expected_organization", GENERIC_ORGANIZATION)
        found = llm_hvaps_extractor.extract_title_and_office_with_llm(item["text"])
        title = found.title if found else None
        office = found.organization if found else None

        if title is None:
            counts["title none"] += 1
        elif expected_title != UNKNOWN_TITLE and _same_title(title, expected_title):
            counts["title right"] += 1
        else:
            counts["title wrong"] += 1
            wrong.append(f"{item['source_job_id']} title: got {title!r}, checked {expected_title!r}")

        if office is None:
            counts["office none"] += 1
        elif expected_office == GENERIC_ORGANIZATION:
            # No checked office for this listing: review these by hand
            counts["office unchecked"] += 1
            wrong.append(f"{item['source_job_id']} office (no checked answer): got {office!r}")
        elif _same_office(office, expected_office):
            counts["office right"] += 1
        else:
            counts["office wrong"] += 1
            wrong.append(f"{item['source_job_id']} office: got {office!r}, checked {expected_office!r}")
        print(f"[{i}/{len(listings)}] {item['source_job_id']}: {title!r} | {office!r}", flush=True)

    print(f"\nModel: {args.model}, {len(listings)} listings")
    for name, n in counts.items():
        print(f"  {name}: {n}")
    if wrong:
        print("\nAccepted but different from the checked answer, or with none to check (review by hand):")
        for line in wrong:
            print("  " + line)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
