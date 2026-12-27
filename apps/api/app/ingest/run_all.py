import logging
from dataclasses import dataclass
from datetime import datetime, timezone

import httpx
from sqlalchemy.orm import Session

from app.ingest.mark_missing_jobs import mark_missing_jobs
from app.ingest.source_registry import SourceAdapter
from app.ingest.upsert_jobs import upsert_jobs
from app.models.sync_runs import SourceSyncRun

logger = logging.getLogger(__name__)


@dataclass
class SyncRunResult:
    status: str
    jobs_found: int = 0
    created: int = 0
    updated: int = 0
    skipped: int = 0
    closed: int = 0
    error: str | None = None
    # The error was the source's site being down or unreachable (see is_outage),
    # not something wrong on our side.
    outage: bool = False


def is_outage(error: Exception) -> bool:
    """Whether a source failed because its site is down, overloaded or unreachable.

    A 4xx (blocked, moved, bad API key), a parse error or a database error is
    not an outage: those don't clear up by waiting.
    """
    if isinstance(error, httpx.HTTPStatusError):
        status = error.response.status_code
        return status == 429 or status >= 500
    return isinstance(error, httpx.TransportError)


def run_all_sources(
    session: Session,
    registry: dict[str, SourceAdapter],
    http_client: httpx.Client,
) -> dict[str, SyncRunResult]:
    results: dict[str, SyncRunResult] = {}

    for name, adapter in registry.items():
        now = datetime.now(timezone.utc)
        sync_run = SourceSyncRun(
            source_system=name,
            started_at=now,
            status="running",
        )
        session.add(sync_run)
        session.commit()

        try:
            source_jobs = adapter.fetch_jobs(http_client)

            # An adapter's [] may hide a swallowed failure. Don't treat that as a
            # successful sync, or mark_missing_jobs would close every open job
            # for the source after a few bad days. Adapters whose [] means the
            # source confirmed zero openings (they raise on failure) set
            # empty_is_authoritative, and sync normally so stale jobs close.
            if not source_jobs and not getattr(adapter, "empty_is_authoritative", False):
                sync_run.status = "empty"
                sync_run.finished_at = datetime.now(timezone.utc)
                session.commit()
                results[name] = SyncRunResult(status="empty")
                logger.warning("Source %s returned no jobs; skipping upsert", name)
                continue

            upsert_result = upsert_jobs(session, source_jobs, now)
            missing_result = mark_missing_jobs(
                session, name, set(upsert_result.seen_ids), now
            )

            sync_run.status = "success"
            sync_run.finished_at = datetime.now(timezone.utc)
            sync_run.jobs_found = len(source_jobs)
            sync_run.jobs_created = upsert_result.created
            sync_run.jobs_updated = upsert_result.updated
            sync_run.jobs_closed = missing_result.closed_count
            session.commit()

            results[name] = SyncRunResult(
                status="success",
                jobs_found=len(source_jobs),
                created=upsert_result.created,
                updated=upsert_result.updated,
                skipped=upsert_result.skipped,
                closed=missing_result.closed_count,
            )
            logger.info(
                "Source %s: found=%d created=%d updated=%d skipped=%d closed=%d",
                name, len(source_jobs), upsert_result.created,
                upsert_result.updated, upsert_result.skipped,
                missing_result.closed_count,
            )
        except Exception as e:
            logger.exception("Source %s failed: %s", name, e)
            # A database error leaves the session unusable until rolled back,
            # which would also fail every source after this one.
            session.rollback()
            sync_run.status = "error"
            sync_run.finished_at = datetime.now(timezone.utc)
            sync_run.error_message = str(e)
            session.commit()

            results[name] = SyncRunResult(
                status="error", error=str(e), outage=is_outage(e)
            )

    return results
