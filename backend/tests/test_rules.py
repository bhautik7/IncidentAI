import uuid

import pytest
from sqlalchemy import func, insert, select
from sqlalchemy.ext.asyncio import create_async_engine

from app import rules
from app.models import AnalysisJob, Deployment, Incident, LogPattern
from app.rules import decide


# Unit tests: rule boundaries. No database.
@pytest.mark.parametrize(
    "recent, baseline, deploy, expected",
    [
        (24, 0, False, None),
        (25, 0, False, ("count_threshold", "Medium")),
        (100, 0, False, ("count_threshold", "High")),
        (250, 0, False, ("count_threshold", "Critical")),
        (4, 0, True, None),
        (5, 0, True, ("new_error_after_deploy", "Critical")),
        (10, 0, False, None),  # no baseline, so no spike
        (10, 12, False, ("rate_spike", "High")),
        (25, 60, False, ("rate_spike", "High")),  # spike High beats count Medium
        (10, 200, False, None),  # below 5x baseline
    ],
)
def test_decide(recent, baseline, deploy, expected):
    d = decide(recent, baseline, deploy)
    result = (d.rule, d.severity) if d else None
    assert result == expected


# Integration tests: real API and database.
async def db(db_url, stmt):
    engine = create_async_engine(db_url)
    try:
        async with engine.begin() as conn:
            result = await conn.execute(stmt)
            return result.all() if result.returns_rows else None
    finally:
        await engine.dispose()


def new_service():
    return f"test-{uuid.uuid4().hex[:8]}"


def batch(service, n, env="prod"):
    return {"service": service, "environment": env, "lines": ["DB timeout"] * n}


async def incidents(db_url, service):
    return await db(
        db_url,
        select(Incident.severity, Incident.detection_rule, Incident.suspected_deployment_id).where(
            Incident.service == service
        ),
    )


async def jobs(db_url, service):
    rows = await db(
        db_url,
        select(func.count())
        .select_from(AnalysisJob)
        .join(Incident)
        .where(Incident.service == service),
    )
    return rows[0][0]


async def test_count_rule_opens_once_then_upgrades(make_client, db_url):
    s = new_service()
    async with make_client() as client:
        await client.post("/api/v1/logs/batch", json=batch(s, 24))
        assert await incidents(db_url, s) == []

        await client.post("/api/v1/logs/batch", json=batch(s, 1))
        assert await incidents(db_url, s) == [("Medium", "count_threshold", None)]

        await client.post("/api/v1/logs/batch", json=batch(s, 75))  # total 100
        assert await incidents(db_url, s) == [("High", "count_threshold", None)]
    assert await jobs(db_url, s) == 1


async def test_new_error_after_deploy_is_critical(make_client, db_url):
    s = new_service()
    rows = await db(
        db_url,
        insert(Deployment)
        .values(
            service=s,
            environment="prod",
            commit_sha=uuid.uuid4().hex,
            repo_full_name="me/app",
        )
        .returning(Deployment.id),
    )
    deploy_id = rows[0][0]
    async with make_client() as client:
        await client.post("/api/v1/logs/batch", json=batch(s, 5))
    assert await incidents(db_url, s) == [("Critical", "new_error_after_deploy", deploy_id)]


async def test_diagnose_never_opens_incidents(make_client, db_url):
    s = new_service()
    async with make_client() as client:
        await client.post("/api/v1/logs/batch", json=batch(s, 30, env="diagnose"))
    assert await incidents(db_url, s) == []


async def test_cooldown_blocks_reopen(make_client, db_url):
    s = new_service()
    async with make_client() as client:
        await client.post("/api/v1/logs/batch", json=batch(s, 1))
        ((pattern_id, fp),) = await db(
            db_url, select(LogPattern.id, LogPattern.fingerprint).where(LogPattern.service == s)
        )
        await db(
            db_url,
            insert(Incident).values(
                service=s,
                environment="prod",
                pattern_id=pattern_id,
                status="resolved",
                severity="Medium",
                detection_rule="count_threshold",
                dedupe_key=f"{s}|prod|{fp}",
                resolved_at=func.now(),
            ),
        )
        await client.post("/api/v1/logs/batch", json=batch(s, 30))
    assert len(await incidents(db_url, s)) == 1  # only the resolved one
    assert await jobs(db_url, s) == 0


async def counts(db_url: str, service: str) -> tuple[int, int]:
    """Return (incidents, jobs) for one service."""
    engine = create_async_engine(db_url)
    async with engine.connect() as conn:
        incidents = (
            await conn.execute(
                select(func.count()).select_from(Incident).where(Incident.service == service)
            )
        ).scalar_one()
        jobs = (
            await conn.execute(
                select(func.count())
                .select_from(AnalysisJob)
                .join(Incident, AnalysisJob.incident_id == Incident.id)
                .where(Incident.service == service)
            )
        ).scalar_one()
    await engine.dispose()
    return incidents, jobs


async def test_job_failure_rolls_back_incident(make_client, db_url, monkeypatch):
    service = f"test-{uuid.uuid4().hex[:8]}"
    real_insert = rules.insert

    def failing_insert(table):
        if table is AnalysisJob:
            raise RuntimeError("job insert failed")
        return real_insert(table)

    monkeypatch.setattr(rules, "insert", failing_insert)

    body = {
        "service": service,
        "environment": "prod",
        "lines": [f"User {i} failed" for i in range(30)],
    }  # above the threshold of 25

    async with make_client() as client:
        try:
            r = await client.post("/api/v1/logs/batch", json=body)
            assert r.status_code == 500
        except RuntimeError:
            pass  # the test client can raise the app error directly

    assert await counts(db_url, service) == (0, 0)

    engine = create_async_engine(db_url)
    async with engine.connect() as conn:
        patterns = (
            await conn.execute(
                select(func.count()).select_from(LogPattern).where(LogPattern.service == service)
            )
        ).scalar_one()
    await engine.dispose()
    assert patterns == 0  # the whole batch rolled back, not only the incident
