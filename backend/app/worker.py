import asyncio
import contextlib
import logging
import signal
import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import timedelta

import httpx
from sqlalchemy import and_, case, func, or_, select, update
from sqlalchemy.ext.asyncio import AsyncEngine

from app.config import Settings
from app.db import make_engine
from app.logs import configure_logging
from app.models import AnalysisJob

log = logging.getLogger(__name__)

LEASE = timedelta(minutes=5)
BASE_BACKOFF_SECONDS = 30
POLL_SECONDS = 2.0
REAP_EVERY_SECONDS = 60
ERROR_MAX_LEN = 2000


@dataclass(frozen=True)
class Claim:
    job_id: int
    incident_id: int
    lease_token: uuid.UUID
    attempts: int


Handler = Callable[[Claim], Awaitable[None]]


def _owned(claim: Claim):
    """Fencing: only the worker with the current lease_token can change the job."""
    return and_(
        AnalysisJob.id == claim.job_id,
        AnalysisJob.lease_token == claim.lease_token,
        AnalysisJob.status == "running",
    )


async def reap_poison_jobs(engine: AsyncEngine) -> int:
    """Mark jobs with no attempts left as failed, so they do not loop forever."""
    stmt = (
        update(AnalysisJob)
        .where(
            AnalysisJob.attempts >= AnalysisJob.max_attempts,
            or_(
                AnalysisJob.status == "pending",
                and_(AnalysisJob.status == "running", AnalysisJob.locked_until < func.now()),
            ),
        )
        .values(
            status="failed",
            lease_token=None,
            locked_until=None,
            last_error=func.coalesce(AnalysisJob.last_error, "max attempts reached"),
        )
    )
    async with engine.begin() as conn:
        result = await conn.execute(stmt)
    return result.rowcount


async def claim_job(engine: AsyncEngine) -> Claim | None:
    """Short transaction: lock one ready job, give it a new lease, commit at once."""
    ready = or_(
        and_(AnalysisJob.status == "pending", AnalysisJob.run_after <= func.now()),
        and_(AnalysisJob.status == "running", AnalysisJob.locked_until < func.now()),
    )
    next_id = (
        select(AnalysisJob.id)
        .where(ready, AnalysisJob.attempts < AnalysisJob.max_attempts)
        .order_by(AnalysisJob.run_after, AnalysisJob.id)
        .limit(1)
        .with_for_update(skip_locked=True)  # other workers skip this row, no waiting
        .scalar_subquery()
    )
    stmt = (
        update(AnalysisJob)
        .where(AnalysisJob.id == next_id)
        .values(
            status="running",
            attempts=AnalysisJob.attempts + 1,
            lease_token=uuid.uuid4(),
            locked_until=func.now() + LEASE,  # database clock, not the worker clock
        )
        .returning(
            AnalysisJob.id, AnalysisJob.incident_id, AnalysisJob.lease_token, AnalysisJob.attempts
        )
    )
    async with engine.begin() as conn:
        row = (await conn.execute(stmt)).one_or_none()
    return Claim(*row) if row else None


async def complete_job(engine: AsyncEngine, claim: Claim) -> bool:
    stmt = (
        update(AnalysisJob)
        .where(_owned(claim))
        .values(status="done", lease_token=None, locked_until=None, last_error=None)
    )
    async with engine.begin() as conn:
        result = await conn.execute(stmt)
    return result.rowcount == 1


async def fail_job(engine: AsyncEngine, claim: Claim, error: str) -> bool:
    """Retry later with exponential backoff: 30s, 60s, 120s. No attempts left: failed."""
    delay = timedelta(seconds=BASE_BACKOFF_SECONDS * 2 ** (claim.attempts - 1))
    stmt = (
        update(AnalysisJob)
        .where(_owned(claim))
        .values(
            status=case(
                (AnalysisJob.attempts >= AnalysisJob.max_attempts, "failed"), else_="pending"
            ),
            run_after=func.now() + delay,
            lease_token=None,
            locked_until=None,
            last_error=error[:ERROR_MAX_LEN],
        )
    )
    async with engine.begin() as conn:
        result = await conn.execute(stmt)
    return result.rowcount == 1


async def run_once(engine: AsyncEngine, handler: Handler) -> bool:
    """Do one job. Return False if the queue is empty."""
    claim = await claim_job(engine)
    if claim is None:
        return False
    # The slow work runs here, outside any transaction. The timeout is shorter than the lease.
    try:
        await asyncio.wait_for(handler(claim), timeout=LEASE.total_seconds() * 0.8)
    except Exception as exc:
        log.exception("job failed", extra={"job_id": claim.job_id})
        await fail_job(engine, claim, repr(exc))
    else:
        if not await complete_job(engine, claim):
            log.warning("lease lost, result dropped", extra={"job_id": claim.job_id})
    return True


async def analyze_incident(incident_id: int) -> None:
    """Placeholder. adds evidence and the LLM."""
    log.info("analyzing incident", extra={"incident_id": incident_id})


async def run_worker(engine: AsyncEngine, handler: Handler, stop: asyncio.Event) -> None:
    loop = asyncio.get_running_loop()
    last_reap = 0.0
    while not stop.is_set():
        try:
            if loop.time() - last_reap >= REAP_EVERY_SECONDS:
                await reap_poison_jobs(engine)
                last_reap = loop.time()
            worked = await run_once(engine, handler)
        except Exception:
            log.exception("worker loop error")  # for example, the database is down
            worked = False
        if not worked:  # empty queue or error: wait, but wake at once on stop
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(stop.wait(), timeout=POLL_SECONDS)


async def main() -> None:
    # Here, not at the top: app.analysis imports app.worker.
    from app.analysis import Analyzer
    from app.llm_clients import build_embedder, build_llm

    settings = Settings()
    configure_logging(settings.log_level)
    engine = make_engine(settings)
    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        loop.add_signal_handler(sig, stop.set)
    # Two shared HTTP clients: they reuse connections. The AI client waits a bit longer
    # than the LLM timeout, so asyncio.timeout in narrate() stops the call first.
    ai_timeout = settings.llm_timeout_seconds + 5
    async with (
        httpx.AsyncClient(base_url="https://api.github.com", timeout=10.0) as github,
        httpx.AsyncClient(timeout=ai_timeout) as ai,
    ):
        analyzer = Analyzer(
            engine,
            settings,
            github,
            embedder=build_embedder(settings, ai),
            llm=build_llm(settings, ai),
            slack_http=ai,
        )
        try:
            await run_worker(engine, analyzer, stop)
        finally:
            await engine.dispose()


if __name__ == "__main__":
    asyncio.run(main())
