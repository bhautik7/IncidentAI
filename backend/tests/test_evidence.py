import asyncio
import uuid
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import insert, select
from sqlalchemy.ext.asyncio import create_async_engine

from app.evidence import (
    DeploymentProvider,
    IncidentContext,
    SimilarIncidentProvider,
    collect_evidence,
    load_context,
)
from app.models import EMBEDDING_DIM, Deployment, Incident, LogPattern
from app.redaction import RedactionBlocked


def one_hot(i: int) -> list[float]:
    v = [0.0] * EMBEDDING_DIM
    v[i] = 1.0
    return v


class FakeEmbedder:
    """No network. Texts with 'timeout' point one way, all others another way."""

    def __init__(self) -> None:
        self.model = f"fake-{uuid.uuid4().hex[:8]}"  # unique: tests do not see each other

    async def embed(self, text: str) -> list[float]:
        return one_hot(0 if "timeout" in text else 1)


@pytest.fixture
async def engine(db_url):
    eng = create_async_engine(db_url)
    yield eng
    await eng.dispose()


async def add_incident(
    engine,
    service,
    template="DB timeout after {NUM} ms",
    first_seen=None,
    status="open",
    embedding=None,
    model=None,
    notes=None,
) -> int:
    key = f"{service}-{uuid.uuid4().hex[:8]}"
    async with engine.begin() as conn:
        pattern_id = (
            await conn.execute(
                insert(LogPattern)
                .values(
                    service=service,
                    environment="prod",
                    fingerprint=key,
                    message_template=template,
                    occurrence_count=1,
                    first_seen_at=first_seen or datetime.now(UTC),
                )
                .returning(LogPattern.id)
            )
        ).scalar_one()
        return (
            await conn.execute(
                insert(Incident)
                .values(
                    service=service,
                    environment="prod",
                    pattern_id=pattern_id,
                    status=status,
                    severity="High",
                    detection_rule="test",
                    dedupe_key=key,
                    reopened_count=0,
                    embedding=embedding,
                    embedding_model=model,
                    resolution_notes=notes,
                )
                .returning(Incident.id)
            )
        ).scalar_one()


async def add_deploy(engine, service, minutes_before, sha) -> None:
    async with engine.begin() as conn:
        await conn.execute(
            insert(Deployment).values(
                service=service,
                environment="prod",
                commit_sha=sha,
                repo_full_name=f"bhautik7/{service}",
                deployed_at=datetime.now(UTC) - timedelta(minutes=minutes_before),
            )
        )


async def test_deploy_in_last_30_minutes_is_suspected(engine):
    service = f"svc-{uuid.uuid4().hex[:8]}"
    await add_deploy(engine, service, minutes_before=120, sha="aaaaaaa")  # too old
    await add_deploy(engine, service, minutes_before=10, sha="bbbbbbb")  # suspect
    await add_deploy(engine, f"other-{uuid.uuid4().hex[:8]}", minutes_before=5, sha="ccccccc")
    incident_id = await add_incident(engine, service)

    ctx = await load_context(engine, incident_id)
    item = await DeploymentProvider().collect(engine, ctx)

    assert item["commit_sha"] == "bbbbbbb"
    async with engine.connect() as conn:
        suspected = (
            await conn.execute(
                select(Incident.suspected_deployment_id).where(Incident.id == incident_id)
            )
        ).scalar_one()
    assert suspected == item["deployment_id"]


async def test_no_deploy_gives_none(engine):
    incident_id = await add_incident(engine, f"svc-{uuid.uuid4().hex[:8]}")
    ctx = await load_context(engine, incident_id)
    assert await DeploymentProvider().collect(engine, ctx) is None


async def test_similar_shows_only_resolved_close_matches(engine):
    embedder = FakeEmbedder()
    service = f"svc-{uuid.uuid4().hex[:8]}"
    match = await add_incident(
        engine,
        service,
        status="resolved",
        embedding=one_hot(0),
        model=embedder.model,
        notes="Raised pool size",
    )
    await add_incident(
        engine,
        service,
        status="resolved",
        embedding=one_hot(1),
        model=embedder.model,
        notes="Unrelated",
    )  # not similar
    await add_incident(
        engine, service, status="open", embedding=one_hot(0), model=embedder.model
    )  # not resolved
    current = await add_incident(engine, service)

    ctx = await load_context(engine, current)
    item = await SimilarIncidentProvider(embedder).collect(engine, ctx)

    assert [m["incident_id"] for m in item["matches"]] == [match]
    assert item["matches"][0]["resolution_notes"] == "Raised pool size"
    assert item["matches"][0]["similarity"] >= 0.75
    async with engine.connect() as conn:  # the embedding is stored for future searches
        stored = (
            await conn.execute(select(Incident.embedding_model).where(Incident.id == current))
        ).scalar_one()
    assert stored == embedder.model


async def test_failing_provider_is_skipped_not_fatal(engine):
    class Broken:
        name = "broken"

        async def collect(self, engine, ctx):
            raise RuntimeError("embedding API down")

    class Slow:
        name = "slow"

        async def collect(self, engine, ctx):
            await asyncio.sleep(5)

    incident_id = await add_incident(engine, f"svc-{uuid.uuid4().hex[:8]}")
    ctx = await load_context(engine, incident_id)
    evidence = await collect_evidence(
        engine, ctx, [Broken(), Slow(), DeploymentProvider()], provider_timeout=0.5
    )

    assert evidence["broken"]["status"] == "skipped"
    assert evidence["slow"]["status"] == "skipped"
    assert evidence["deployment"]["status"] == "empty"  # ran fine, found nothing


async def test_secret_never_goes_to_the_embedding_api():
    calls: list[str] = []

    class Spy(FakeEmbedder):
        async def embed(self, text: str) -> list[float]:
            calls.append(text)
            return await super().embed(text)

    ctx = IncidentContext(
        incident_id=1,
        service="pay",
        environment="prod",
        first_seen_at=datetime.now(UTC),
        message_template="login failed password=hunter2",  # masking failed at ingest
        exception_type=None,
        http_status_code=None,
    )
    with pytest.raises(RedactionBlocked):
        await SimilarIncidentProvider(Spy()).collect(None, ctx)
    assert calls == []
