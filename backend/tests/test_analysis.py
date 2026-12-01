import json
import uuid
from datetime import UTC, datetime, timedelta

import httpx
import pytest
from sqlalchemy import delete, func, insert, select, update
from sqlalchemy.ext.asyncio import create_async_engine

from app.analysis import Analyzer, LeaseLost
from app.config import Settings
from app.models import AnalysisJob, Deployment, Incident, IncidentAnalysis, LogPattern
from app.worker import claim_job


@pytest.fixture
async def engine(db_url):
    eng = create_async_engine(db_url)
    async with eng.begin() as conn:
        await conn.execute(delete(AnalysisJob))  # empty queue: claim_job takes our job
    yield eng
    await eng.dispose()


def github() -> httpx.AsyncClient:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "sha": "abc1234",
                "files": [
                    {
                        "filename": "app/db.py",
                        "status": "modified",
                        "additions": 1,
                        "deletions": 1,
                        "patch": "-pool_size=20\n+pool_size=2",
                    }
                ],
            },
        )

    return httpx.AsyncClient(
        transport=httpx.MockTransport(handler), base_url="https://api.github.com"
    )


class FakeLLM:
    model = "fake-1"

    async def complete(self, system: str, user: str) -> str:
        return json.dumps(
            {
                "summary": "payments fails with DB timeouts.",
                "probable_cause": "Commit abc1234 changed pool_size from 20 to 2.",
                "suggested_actions": ["Set pool_size back to 20."],
                "confidence": "High",
            }
        )


async def setup_incident(engine, with_deploy: bool) -> int:
    service = f"an-{uuid.uuid4().hex[:8]}"
    async with engine.begin() as conn:
        if with_deploy:
            await conn.execute(
                insert(Deployment).values(
                    service=service,
                    environment="prod",
                    commit_sha="abc1234",
                    repo_full_name=f"bhautik7/{service}",
                    deployed_at=datetime.now(UTC) - timedelta(minutes=5),
                )
            )
        pattern_id = (
            await conn.execute(
                insert(LogPattern)
                .values(
                    service=service,
                    environment="prod",
                    fingerprint=service,
                    message_template="DB timeout after {NUM} ms",
                    occurrence_count=30,
                )
                .returning(LogPattern.id)
            )
        ).scalar_one()
        incident_id = (
            await conn.execute(
                insert(Incident)
                .values(
                    service=service,
                    environment="prod",
                    pattern_id=pattern_id,
                    status="open",
                    severity="Critical",
                    detection_rule="test",
                    dedupe_key=service,
                    reopened_count=0,
                )
                .returning(Incident.id)
            )
        ).scalar_one()
        await conn.execute(insert(AnalysisJob).values(incident_id=incident_id))
    return incident_id


async def analyses(engine, incident_id):
    async with engine.connect() as conn:
        return (
            await conn.execute(
                select(IncidentAnalysis).where(IncidentAnalysis.incident_id == incident_id)
            )
        ).all()


async def job_status(engine, job_id):
    async with engine.connect() as conn:
        return (
            await conn.execute(select(AnalysisJob.status).where(AnalysisJob.id == job_id))
        ).scalar_one()


async def test_deploy_and_diff_give_high_confidence(engine):
    incident_id = await setup_incident(engine, with_deploy=True)
    claim = await claim_job(engine)
    async with github() as http:
        await Analyzer(engine, Settings(), http)(claim)

    [row] = await analyses(engine, incident_id)
    assert await job_status(engine, claim.job_id) == "done"  # same transaction as the row
    assert row.confidence == "High"
    assert row.evidence["deployment"]["status"] == "ok"
    assert row.evidence["diff"]["status"] == "ok"
    assert row.llm_model == "none"


async def test_llm_answer_is_saved(engine):
    incident_id = await setup_incident(engine, with_deploy=True)
    claim = await claim_job(engine)
    async with github() as http:
        await Analyzer(engine, Settings(), http, llm=FakeLLM())(claim)

    [row] = await analyses(engine, incident_id)
    assert row.llm_model == "fake-1"
    assert row.probable_cause == "Commit abc1234 changed pool_size from 20 to 2."
    assert row.evidence["narration"]["fallback_reason"] is None


async def test_no_evidence_still_saves_low(engine):
    incident_id = await setup_incident(engine, with_deploy=False)
    claim = await claim_job(engine)
    async with github() as http:
        await Analyzer(engine, Settings(), http)(claim)

    [row] = await analyses(engine, incident_id)
    assert row.confidence == "Low"
    assert row.evidence["diff"]["status"] == "empty"


async def test_stale_worker_saves_nothing(engine):
    incident_id = await setup_incident(engine, with_deploy=True)
    old = await claim_job(engine)
    async with engine.begin() as conn:  # lease expires, another worker claims the job
        await conn.execute(
            update(AnalysisJob)
            .where(AnalysisJob.id == old.job_id)
            .values(locked_until=func.now() - timedelta(seconds=1))
        )
    await claim_job(engine)

    async with github() as http:
        with pytest.raises(LeaseLost):
            await Analyzer(engine, Settings(), http)(old)
    assert await analyses(engine, incident_id) == []


async def test_saved_job_cannot_be_saved_again(engine):
    """A second run of the same claim (for example, after a crash in Slack) adds nothing."""
    incident_id = await setup_incident(engine, with_deploy=True)
    claim = await claim_job(engine)
    async with github() as http:
        await Analyzer(engine, Settings(), http)(claim)
        with pytest.raises(LeaseLost):
            await Analyzer(engine, Settings(), http)(claim)
    assert len(await analyses(engine, incident_id)) == 1
