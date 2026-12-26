"""Scheduled ingestion cron job.

Runs every source adapter, including the Playwright-based CSOD sites and the
HVAPS Gmail adapter, and upserts results directly into the database.
Executed daily by the `ingest-cron` Railway service (built from Dockerfile
with INSTALL_CHROMIUM=1).
"""

import logging
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session as DbSession, sessionmaker

# Make `app` importable when run as `python scripts/cron_ingest.py`.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.config import Settings
from app.db import get_engine
from app.ingest.adapters.aoc_usajobs import AocUsajobsAdapter
from app.ingest.adapters.cbo_bizmerlin import CboBizmerlinAdapter
from app.ingest.adapters.csod import (
    CsodAdapter,
    HOUSE_CAO_CONFIG,
    HOUSE_CLERK_CONFIG,
    HOUSE_GREEN_GOLD_CONFIG,
    HOUSE_SAA_CONFIG,
    USCP_CONFIG,
)
from app.ingest.adapters.house_dems_resumebank import HouseDemsResumebankAdapter
from app.ingest.adapters.hvaps_email import HvapsEmailAdapter
from app.ingest.adapters.loc import LocAdapter
from app.ingest.adapters.manual import ManualAdapter
from app.ingest.adapters.senate import SenateAdapter
from app.ingest.adapters.usajobs import UsajobsAdapter, GAO_CONFIG, GPO_CONFIG
from app.ingest.run_all import SyncRunResult, run_all_sources
from app.models.sync_runs import SourceSyncRun

logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
logger = logging.getLogger(__name__)

# Sources that may legitimately return 0 jobs (no openings, or no credentials).
# CSOD sources aren't listed: a site that confirms it has no openings syncs as
# "success", and one that can't be read is an "error".
ALLOW_EMPTY = {
    "aoc-usajobs",
    "gao-usajobs",
    "gpo-usajobs",
    "cbo-bizmerlin",
    "house-hvaps",
}

# Sources that fail are run again at the end, after each of these waits, until
# they succeed. loc.gov in particular has bad spells that outlast an adapter's
# own retries: empty for ~3 minutes on 2026-12-07, and Cloudflare 525s then 503s
# for over 8 minutes on 2026-12-13 and 12-14. The waits add up to 45 minutes,
# plus the time each retry pass itself takes.
RETRY_PASS_DELAYS_SECONDS = (300.0, 900.0, 1500.0)

# A source whose site is still down after every retry only fails the run if it
# hasn't synced for this long. No retry window outlasts every outage (loc.gov
# was down for over an hour on 2026-12-26), and a missed day costs little: the
# source's open jobs stay open and the next daily run catches up. 60 hours lets
# two daily runs in a row miss (as on 2026-12-13 and 12-14) and fails the third.
OUTAGE_GRACE = timedelta(hours=60)


def build_registry(settings: Settings):
    registry = {
        # First, so an HVAPS or Domewatch copy of a manual listing is skipped.
        "manual": ManualAdapter(),
        "senate-webscribble": SenateAdapter(),
        "loc-careers": LocAdapter(),
        "house-dems-resumebank": HouseDemsResumebankAdapter(),
    }
    if settings.usajobs_api_key:
        uj_kwargs = dict(
            api_key=settings.usajobs_api_key,
            user_agent_email=settings.usajobs_user_agent_email or "",
        )
        registry["aoc-usajobs"] = AocUsajobsAdapter(**uj_kwargs)
        registry["gao-usajobs"] = UsajobsAdapter(GAO_CONFIG, **uj_kwargs)
        registry["gpo-usajobs"] = UsajobsAdapter(GPO_CONFIG, **uj_kwargs)

    registry["cbo-bizmerlin"] = CboBizmerlinAdapter()
    # After house-dems-resumebank so cross-source dedup matches existing rows.
    registry["house-hvaps"] = HvapsEmailAdapter()

    # Browser-based sources last: slowest and most likely to fail.
    for config in (
        HOUSE_CAO_CONFIG,
        HOUSE_CLERK_CONFIG,
        HOUSE_SAA_CONFIG,
        HOUSE_GREEN_GOLD_CONFIG,
        USCP_CONFIG,
    ):
        registry[config.source_system] = CsodAdapter(config)
    return registry


def failed_sources(results: dict[str, SyncRunResult]) -> list[str]:
    """Sources that errored, or returned no jobs without being allowed to."""
    return [
        name
        for name, r in results.items()
        if r.status == "error" or (r.status == "empty" and name not in ALLOW_EMPTY)
    ]


def tolerated_outages(
    session: DbSession, results: dict[str, SyncRunResult], now: datetime
) -> list[str]:
    """Failed sources whose site is down but that synced within OUTAGE_GRACE."""
    down = [name for name in failed_sources(results) if results[name].outage]
    if not down:
        return []
    recently_synced = set(
        session.scalars(
            select(SourceSyncRun.source_system).where(
                SourceSyncRun.source_system.in_(down),
                SourceSyncRun.status == "success",
                SourceSyncRun.started_at >= now - OUTAGE_GRACE,
            )
        )
    )
    return [name for name in down if name in recently_synced]


def main():
    settings = Settings()
    engine = get_engine()
    Session = sessionmaker(bind=engine)
    session = Session()

    registry = build_registry(settings)
    logger.info("Starting scheduled ingestion for %d sources", len(registry))

    try:
        with httpx.Client(timeout=60.0) as client:
            results = run_all_sources(session, registry, client)
            for delay in RETRY_PASS_DELAYS_SECONDS:
                retry = failed_sources(results)
                if not retry:
                    break
                logger.warning("Retrying %s in %.0fs", ", ".join(retry), delay)
                time.sleep(delay)
                results.update(
                    run_all_sources(
                        session, {name: registry[name] for name in retry}, client
                    )
                )
        tolerated = tolerated_outages(session, results, datetime.now(timezone.utc))
    finally:
        session.close()
        engine.dispose()

    for name, r in results.items():
        status = f"  {name}: {r.status} — found={r.jobs_found} created={r.created} updated={r.updated} closed={r.closed}"
        if r.error:
            status += f" error={r.error}"
        print(status)

    if tolerated:
        logger.warning(
            "Site down, skipped until the next run (last synced within %.0fh): %s",
            OUTAGE_GRACE.total_seconds() / 3600,
            ", ".join(tolerated),
        )
    failures = [name for name in failed_sources(results) if name not in tolerated]
    if failures:
        logger.error("Sources failed or returned no jobs: %s", ", ".join(failures))
        sys.exit(1)

    logger.info("Scheduled ingestion complete")


if __name__ == "__main__":
    main()
