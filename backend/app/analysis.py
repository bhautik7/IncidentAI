import logging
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
from app.file_selector import make_chooser
from app.gitdiff import fetch_commit_diff
from app.models import AnalysisJob, IncidentAnalysis
from app.narrator import LLMClient, Narration, from_ranker, narrate
from app.ranker import rank
from app.slack import notify
from app.worker import Claim

log = logging.getLogger(__name__)

PROMPT_VERSION = "narrator-v1"


class LeaseLost(Exception):
    """Another worker owns this job now. Drop the result."""


class GitDiffProvider:
    name = "diff"

    def __init__(
        self,
        http: httpx.AsyncClient,
        deploy: dict[str, Any],
        settings: Settings,
        llm: LLMClient | None = None,
    ) -> None:
        self.http = http
        self.deploy = deploy
        self.settings = settings
        self.llm = llm

    async def collect(self, engine: AsyncEngine, ctx: IncidentContext) -> dict[str, Any]:
        choose = None
        if self.llm is not None:
            choose = make_chooser(
                self.llm, ctx.service, ctx.message_template, self.settings.llm_timeout_seconds
            )
        return await fetch_commit_diff(
            self.http,
            self.deploy["repo_full_name"],
            self.deploy["commit_sha"],
            token=(
                self.settings.github_token.get_secret_value()
                if self.settings.github_token
                else None
            ),
            max_files=self.settings.diff_max_files,
            max_lines=self.settings.diff_max_lines,
            max_lines_per_file=self.settings.diff_max_lines_per_file,
            choose=choose,
        )


class Analyzer:
    """The worker handler: evidence, ranker, LLM narrator, then a fenced save."""

    def __init__(
        self,
        engine: AsyncEngine,
        settings: Settings,
        http: httpx.AsyncClient,
        embedder: Embedder | None = None,
        llm: LLMClient | None = None,
        slack_http: httpx.AsyncClient | None = None,
    ) -> None:
        self.engine = engine
        self.settings = settings
        self.http = http
        self.embedder = embedder
        self.llm = llm
        self.slack_http = slack_http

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
                self.engine,
                ctx,
                [GitDiffProvider(self.http, deploy["data"], self.settings, self.llm)],
            )
        else:
            evidence["diff"] = {"status": "empty"}

        ranked = rank(ctx, evidence)

        # Stage 3: the LLM explains the evidence. No key or any failure: use the ranker.
        if self.llm is None:
            narration = from_ranker(ranked, "no_llm", {})
        else:
            narration = await narrate(
                self.llm,
                ctx,
                ranked,
                evidence,
                llm_timeout=self.settings.llm_timeout_seconds,
                max_redactions=self.settings.llm_max_redactions,
            )
        evidence["narration"] = {
            "llm_model": narration.llm_model,
            "fallback_reason": narration.fallback_reason,
            "redactions": narration.redactions,
        }
        await self._save(claim, narration, evidence)
        # After the save: the card shows the saved answer. notify never raises.
        if self.slack_http is not None:
            await notify(
                self.engine,
                self.slack_http,
                self.settings,
                incident_id=ctx.incident_id,
                service=ctx.service,
                environment=ctx.environment,
                summary=narration.summary,
                probable_cause=narration.probable_cause,
                confidence=narration.confidence,
            )

    async def _save(self, claim: Claim, narration: Narration, evidence: dict[str, Any]) -> None:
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
            await conn.execute(
                insert(IncidentAnalysis).values(
                    incident_id=claim.incident_id,
                    prompt_version=PROMPT_VERSION,
                    summary=narration.summary,
                    probable_cause=narration.probable_cause,
                    suggested_actions=narration.suggested_actions,
                    confidence=narration.confidence,
                    evidence=evidence,
                    llm_model=narration.llm_model,
                )
            )
