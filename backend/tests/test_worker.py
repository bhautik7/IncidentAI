import asyncio
import uuid
from datetime import timedelta

import pytest
from sqlalchemy import delete, func, insert, select, update
from sqlalchemy.ext.asyncio import create_async_engine

from app.models import AnalysisJob, Incident, LogPattern
from app.worker import (
    LeaseLost,
    claim_job,
    complete_job,
    fail_job,
    finish_job,
    reap_poison_jobs,
    run_once,
)


@pytest.fixture
async def engine(db_url):
    eng = create_async_engine(db_url)
    async with eng.begin() as conn:
        await conn.execute(delete(AnalysisJob))  # each test starts with an empty queue
    yield eng
    await eng.dispose()


async def add_job(engine, **values) -> int:
    key = f"w-{uuid.uuid4().hex[:8]}"
    async with engine.begin() as conn:
        pattern_id = (
            await conn.execute(
                insert(LogPattern)
                .values(
                    service=key,
                    environment="prod",
                    fingerprint=key,
                    message_template="x",
                    occurrence_count=1,
                )
                .returning(LogPattern.id)
            )
        ).scalar_one()
        incident_id = (
            await conn.execute(
                insert(Incident)
                .values(
                    service=key,
                    environment="prod",
                    pattern_id=pattern_id,
                    status="open",
                    severity="High",
                    detection_rule="test",
                    dedupe_key=key,
                    reopened_count=0,
                )
                .returning(Incident.id)
            )
        ).scalar_one()
        return (
            await conn.execute(
                insert(AnalysisJob)
                .values(incident_id=incident_id, **values)
                .returning(AnalysisJob.id)
            )
        ).scalar_one()


async def job_row(engine, job_id):
    async with engine.connect() as conn:
        return (
            await conn.execute(
                select(AnalysisJob.status, AnalysisJob.attempts, AnalysisJob.last_error).where(
                    AnalysisJob.id == job_id
                )
            )
        ).one()


async def test_two_workers_never_get_the_same_job(engine):
    await add_job(engine)
    await add_job(engine)
    a, b = await asyncio.gather(claim_job(engine), claim_job(engine))
    assert a is not None and b is not None
    assert a.job_id != b.job_id
    assert await claim_job(engine) is None  # queue is empty now


async def test_stale_worker_cannot_complete(engine):
    job_id = await add_job(engine)
    old = await claim_job(engine)
    async with engine.begin() as conn:  # the old worker is too slow: its lease expires
        await conn.execute(
            update(AnalysisJob)
            .where(AnalysisJob.id == job_id)
            .values(locked_until=func.now() - timedelta(seconds=1))
        )
    new = await claim_job(engine)
    assert new.job_id == job_id
    assert new.lease_token != old.lease_token
    assert await complete_job(engine, old) is False  # fenced out
    assert await complete_job(engine, new) is True
    assert (await job_row(engine, job_id)).status == "done"


async def test_failed_job_waits_before_retry(engine):
    job_id = await add_job(engine)
    claim = await claim_job(engine)
    assert await fail_job(engine, claim, "LLM timeout") is True
    assert tuple(await job_row(engine, job_id)) == ("pending", 1, "LLM timeout")
    assert await claim_job(engine) is None  # run_after is in the future


async def test_poison_job_is_marked_failed(engine):
    job_id = await add_job(engine, attempts=3, max_attempts=3)
    assert await reap_poison_jobs(engine) == 1
    assert await claim_job(engine) is None
    assert (await job_row(engine, job_id)).status == "failed"


async def test_lease_lost_is_a_clean_drop(engine):
    job_id = await add_job(engine)

    async def stale_handler(claim):
        raise LeaseLost(f"job {claim.job_id}")

    assert await run_once(engine, stale_handler) is True
    row = await job_row(engine, job_id)
    assert row.status == "running"  # not failed, no error written: the new owner has it
    assert row.last_error is None


async def test_handler_finishes_job_in_its_own_transaction(engine):
    job_id = await add_job(engine)

    async def handler(claim):
        async with engine.begin() as conn:
            await finish_job(conn, claim)

    assert await run_once(engine, handler) is True
    assert (await job_row(engine, job_id)).status == "done"


async def test_error_after_finish_changes_nothing(engine):
    job_id = await add_job(engine)

    async def handler(claim):
        async with engine.begin() as conn:
            await finish_job(conn, claim)
        raise RuntimeError("slack exploded")  # after the commit

    await run_once(engine, handler)
    assert tuple(await job_row(engine, job_id)) == ("done", 1, None)  # fail_job was fenced
