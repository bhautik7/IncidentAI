import logging
from dataclasses import asdict
from typing import Any

import httpx
from sqlalchemy import insert, select
from sqlalchemy.ext.asyncio import AsyncEngine

from app.config import Settings
from app.evidence import (
    DeploymentProvider,
    Embedder,
    EvidenceProvider,
    IncidentContext,
    SimilarIncidentProvider,
    collect_evidence,
    load_context,
)
from app.gitdiff import fetch_commit_diff
from app.models import AnalysisJob, IncidentAnalysis
from app.ranker import rank
from app.worker import Claim

log = logging.getLogger(__name__)

PROMPT_VERSION = "ranker-v1"  # it will changes when the LLM writes the analysis


class LeaseLost(Exception):
    """Another worker owns this job now. Drop the result."""


class GitDiffProvider:
    name = "diff"

    def __init__(self, http: httpx.AsyncClient, deploy: dict[str, Any], settings: Settings) -> None:
        self.http = http
        self.deploy = deploy
        self.settings = settings

    async def collect(self, engine: AsyncEngine, ctx: IncidentContext) -> dict[str, Any]:
        return await fetch_commit_diff(
            self.http,
            self.deploy["repo_full_name"],
            self.deploy["commit_sha"],
            token=self.settings.github_token,
            max_files=self.settings.diff_max_files,
            max_lines=self.settings.diff_max_lines,
            max_lines_per_file=self.settings.diff_max_lines_per_file,
        )


class Analyzer:
    """The worker handler: evidence, then ranker, then a fenced save."""

    def __init__(
        self,
        engine: AsyncEngine,
        settings: Settings,
        http: httpx.AsyncClient,
        embedder: Embedder | None = None,
    ) -> None:
        self.engine = engine
        self.settings = settings
        self.http = http
        self.embedder = embedder

    async def __call__(self, claim: Claim) -> None:
        ctx = await load_context(self.engine, claim.incident_id)

        # Stage 1: independent providers, in parallel.
        providers: list[EvidenceProvider] = [DeploymentProvider()]
        if self.embedder is not None:
            providers.append(SimilarIncidentProvider(self.embedder))
        evidence = await collect_evidence(self.engine, ctx, providers)
        if self.embedder is None:
            evidence["similar_incidents"] = {"status": "skipped", "reason": "no embedder"}

        # Stage 2: the diff needs the deploy from stage 1.
        deploy = evidence["deployment"]
        if deploy["status"] == "ok":
            evidence |= await collect_evidence(
                self.engine, ctx, [GitDiffProvider(self.http, deploy["data"], self.settings)]
            )
        else:
            evidence["diff"] = {"status": "empty"}

        ranked = rank(ctx, evidence)
        await self._save(claim, ranked, evidence)

    async def _save(self, claim: Claim, ranked, evidence: dict[str, Any]) -> None:
        async with self.engine.begin() as conn:
            # Lock our job row. A reclaim uses SKIP LOCKED, so it cannot take the job
            # while we save. If the token changed, we are a stale worker.
            owned = (
                await conn.execute(
                    select(AnalysisJob.id)
                    .where(
                        AnalysisJob.id == claim.job_id,
                        AnalysisJob.lease_token == claim.lease_token,
                        AnalysisJob.status == "running",
                    )
                    .with_for_update()
                )
            ).first()
            if owned is None:
                raise LeaseLost(f"job {claim.job_id}")
            data = asdict(ranked)
            await conn.execute(
                insert(IncidentAnalysis).values(
                    incident_id=claim.incident_id,
                    prompt_version=PROMPT_VERSION,
                    summary=data["summary"],
                    probable_cause=data["probable_cause"],
                    suggested_actions=data["suggested_actions"],
                    confidence=data["confidence"],
                    evidence=evidence,
                    llm_model="none",
                )
            )
