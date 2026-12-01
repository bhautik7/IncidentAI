import asyncio
import logging
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any, Protocol

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncEngine

from app.models import EMBEDDING_DIM, Deployment, Incident, LogPattern
from app.redaction import gate

log = logging.getLogger(__name__)

DEPLOY_WINDOW = timedelta(minutes=30)
SIMILARITY_CUTOFF = 0.75
SIMILAR_LIMIT = 3
PROVIDER_TIMEOUT_SECONDS = 10.0


@dataclass(frozen=True)
class IncidentContext:
    incident_id: int
    service: str
    environment: str
    first_seen_at: datetime
    message_template: str
    exception_type: str | None
    http_status_code: int | None


class EvidenceProvider(Protocol):
    name: str

    async def collect(self, engine: AsyncEngine, ctx: IncidentContext) -> dict[str, Any] | None: ...


class Embedder(Protocol):
    model: str

    async def embed(self, text: str) -> list[float]: ...


async def load_context(engine: AsyncEngine, incident_id: int) -> IncidentContext:
    """One query: the incident joined with its pattern."""
    stmt = (
        select(
            Incident.id,
            Incident.service,
            Incident.environment,
            LogPattern.first_seen_at,
            LogPattern.message_template,
            LogPattern.exception_type,
            LogPattern.http_status_code,
        )
        .join(LogPattern, Incident.pattern_id == LogPattern.id)
        .where(Incident.id == incident_id)
    )
    async with engine.connect() as conn:
        row = (await conn.execute(stmt)).one_or_none()
    if row is None:
        raise LookupError(f"incident {incident_id} not found")
    return IncidentContext(*row)


class DeploymentProvider:
    """The last deploy of the same service and environment before the error started."""

    name = "deployment"

    def __init__(self, window: timedelta = DEPLOY_WINDOW) -> None:
        self.window = window

    async def collect(self, engine: AsyncEngine, ctx: IncidentContext) -> dict[str, Any] | None:
        stmt = (
            select(
                Deployment.id,
                Deployment.commit_sha,
                Deployment.repo_full_name,
                Deployment.version,
                Deployment.deployed_at,
            )
            .where(
                Deployment.service == ctx.service,
                Deployment.environment == ctx.environment,
                Deployment.deployed_at <= ctx.first_seen_at,
                Deployment.deployed_at >= ctx.first_seen_at - self.window,
            )
            .order_by(Deployment.deployed_at.desc())  # uses ix_deployments_lookup
            .limit(1)
        )
        async with engine.begin() as conn:
            row = (await conn.execute(stmt)).one_or_none()
            if row is None:
                return None
            await conn.execute(
                update(Incident)
                .where(Incident.id == ctx.incident_id)
                .values(suspected_deployment_id=row.id)
            )
        return {
            "deployment_id": row.id,
            "commit_sha": row.commit_sha,
            "repo_full_name": row.repo_full_name,
            "version": row.version,
            "deployed_at": row.deployed_at.isoformat(),
            "minutes_before_error": round(
                (ctx.first_seen_at - row.deployed_at).total_seconds() / 60, 1
            ),
        }


class SimilarIncidentProvider:
    """Past resolved incidents with the same kind of problem, and how they were fixed."""

    name = "similar_incidents"

    def __init__(
        self, embedder: Embedder, cutoff: float = SIMILARITY_CUTOFF, limit: int = SIMILAR_LIMIT
    ) -> None:
        self.embedder = embedder
        self.cutoff = cutoff
        self.limit = limit

    @staticmethod
    def signature(ctx: IncidentContext) -> str:
        """Only the problem signature. Masked template, so no secrets go to the embedding API."""
        return " | ".join([ctx.service, ctx.exception_type or "", ctx.message_template])

    async def collect(self, engine: AsyncEngine, ctx: IncidentContext) -> dict[str, Any] | None:
        # The template is masked at ingest, but the embedding API is outside our trust
        # line. Any secret left here: fail closed (RedactionBlocked = provider skipped).
        text, _ = gate(self.signature(ctx), max_redactions=0)
        # Network call first, with no DB connection held open.
        vector = await self.embedder.embed(text)
        if len(vector) != EMBEDDING_DIM:
            raise ValueError(f"embedding has {len(vector)} dims, expected {EMBEDDING_DIM}")

        distance = Incident.embedding.cosine_distance(vector)
        stmt = (
            select(
                Incident.id,
                Incident.resolution_notes,
                Incident.resolved_at,
                distance.label("distance"),
            )
            .where(
                Incident.status == "resolved",
                Incident.id != ctx.incident_id,  # never match itself
                Incident.embedding_model == self.embedder.model,  # same model only
                Incident.embedding.is_not(None),
            )
            .order_by(distance)  # uses the HNSW index
            .limit(self.limit)
        )
        async with engine.begin() as conn:
            await conn.execute(
                update(Incident)
                .where(Incident.id == ctx.incident_id)
                .values(embedding=vector, embedding_model=self.embedder.model)
            )
            rows = (await conn.execute(stmt)).all()

        matches = [
            {
                "incident_id": r.id,
                "similarity": round(1 - r.distance, 3),
                "resolution_notes": r.resolution_notes,
                "resolved_at": r.resolved_at.isoformat() if r.resolved_at else None,
            }
            for r in rows
            if 1 - r.distance >= self.cutoff
        ]
        return {"matches": matches} if matches else None


async def _run(
    provider: EvidenceProvider, engine: AsyncEngine, ctx: IncidentContext, provider_timeout: float
) -> dict[str, Any]:
    try:
        async with asyncio.timeout(provider_timeout):
            data = await provider.collect(engine, ctx)
    except Exception as exc:
        log.warning(
            "evidence provider skipped",
            extra={
                "provider": provider.name,
                "incident_id": ctx.incident_id,
                "error": repr(exc),
            },
        )
        # Only the error type. The message can contain data we must not send to the LLM.
        return {"status": "skipped", "reason": type(exc).__name__}
    if data is None:
        return {"status": "empty"}
    return {"status": "ok", "data": data}


async def collect_evidence(
    engine: AsyncEngine,
    ctx: IncidentContext,
    providers: list[EvidenceProvider],
    provider_timeout: float = PROVIDER_TIMEOUT_SECONDS,
) -> dict[str, dict[str, Any]]:
    """Run all providers at the same time. One failure never stops the others."""
    results = await asyncio.gather(*(_run(p, engine, ctx, provider_timeout) for p in providers))
    return {p.name: r for p, r in zip(providers, results, strict=True)}
