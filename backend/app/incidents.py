from collections import Counter
from datetime import datetime
from typing import Literal

from fastapi import APIRouter, HTTPException, Path, Query, Request
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import func, literal_column, select, text, true, update
from sqlalchemy.dialects.postgresql import insert

from app.models import AnalysisJob, Incident, IncidentAnalysis, LogPattern, RawLogSample
from app.normalizer import fingerprint, normalize

router = APIRouter(prefix="/api/v1")

DEFAULT_LIMIT = 20
MAX_LIMIT = 100

DIAGNOSE_ENV = "diagnose"
MAX_PASTE_CHARS = 200_000
MAX_PASTE_LINES = 5_000


class DiagnoseIn(BaseModel):
    service: str = Field(min_length=1, max_length=100)
    text: str = Field(max_length=MAX_PASTE_CHARS)

    @field_validator("text")
    @classmethod
    def has_lines(cls, v: str) -> str:
        if not v.strip():
            raise ValueError("text must have at least one line")
        return v


class DiagnoseOut(BaseModel):
    incident_id: int
    created: bool


@router.post("/diagnose", status_code=202)
async def diagnose(body: DiagnoseIn, request: Request) -> DiagnoseOut:
    lines = [ln for ln in body.text.splitlines() if ln.strip()][:MAX_PASTE_LINES]

    # 1. Normalize in Python and find the most common pattern. No DB work per line.
    counts: Counter[str] = Counter()
    first_by_fp = {}
    for line in lines:
        n = normalize(line)
        fp = fingerprint(body.service, DIAGNOSE_ENV, n)
        counts[fp] += 1
        first_by_fp.setdefault(fp, n)
    fp, count = counts.most_common(1)[0]
    n = first_by_fp[fp]

    async with request.app.state.engine.begin() as conn:
        # 2. Upsert the pattern (the same as ingest, but in the diagnose environment).
        pattern_id = (
            await conn.execute(
                insert(LogPattern)
                .values(
                    service=body.service,
                    environment=DIAGNOSE_ENV,
                    fingerprint=fp,
                    message_template=n.template,
                    http_status_code=n.http_status_code,
                    occurrence_count=count,
                )
                .on_conflict_do_update(
                    index_elements=["fingerprint"],
                    set_={
                        "occurrence_count": LogPattern.occurrence_count + count,
                        "last_seen_at": func.now(),
                    },
                )
                .returning(LogPattern.id)
            )
        ).scalar_one()
        await conn.execute(
            insert(RawLogSample).values(
                pattern_id=pattern_id, masked_sample=n.masked, occurred_at=func.now()
            )
        )

        # 3. One open incident per pattern. The partial unique index stops duplicates.
        stmt = insert(Incident).values(
            service=body.service,
            environment=DIAGNOSE_ENV,
            pattern_id=pattern_id,
            status="open",
            severity="Low",  # same casing as rules.py
            detection_rule="manual",
            dedupe_key=f"{body.service}|{DIAGNOSE_ENV}|{fp}",
        )
        stmt = stmt.on_conflict_do_update(
            index_elements=["dedupe_key"],
            index_where=text("status = 'open'"),
            set_={"severity": stmt.excluded.severity},  # no change, but RETURNING gives the row
        ).returning(Incident.id, literal_column("(xmax = 0)").label("created"))
        row = (await conn.execute(stmt)).one()

        # 4. Queue the analysis only for a new incident. A second paste does not pay again.
        if row.created:
            await conn.execute(insert(AnalysisJob).values(incident_id=row.id))

    return DiagnoseOut(incident_id=row.id, created=row.created)


class IncidentSummary(BaseModel):
    id: int
    service: str
    environment: str
    status: str
    severity: str
    detection_rule: str
    created_at: datetime
    resolved_at: datetime | None


class IncidentPage(BaseModel):
    items: list[IncidentSummary]
    next_cursor: str | None  # None = last page


class AnalysisOut(BaseModel):
    summary: str
    probable_cause: str
    suggested_actions: list[str]
    confidence: str
    llm_model: str
    prompt_version: str
    created_at: datetime


class IncidentDetail(IncidentSummary):
    message_template: str
    exception_type: str | None
    http_status_code: int | None
    resolution_notes: str | None
    analysis: AnalysisOut | None


class ResolveIn(BaseModel):
    resolution_notes: str = Field(max_length=5000)

    @field_validator("resolution_notes")
    @classmethod
    def not_blank(cls, v: str) -> str:
        v = v.strip()
        if not v:
            raise ValueError("resolution_notes must not be empty")
        return v


class ResolveOut(BaseModel):
    id: int
    status: str
    resolved_at: datetime


@router.post("/incidents/{incident_id}/resolve")
async def resolve_incident(
    body: ResolveIn, request: Request, incident_id: int = Path(gt=0, le=2**63 - 1)
) -> ResolveOut:
    # One conditional UPDATE. If 2 requests come at the same time, only one gets a row.
    stmt = (
        update(Incident)
        .where(Incident.id == incident_id, Incident.status == "open")
        .values(
            status="resolved",
            resolved_at=func.now(),
            resolution_notes=body.resolution_notes,
            resolved_by="user",
        )
        .returning(Incident.id, Incident.status, Incident.resolved_at)
    )
    async with request.app.state.engine.begin() as conn:
        row = (await conn.execute(stmt)).one_or_none()
        if row is None:
            # Slow path, only on failure: tell "not found" from "already resolved".
            exists = (
                await conn.execute(select(Incident.id).where(Incident.id == incident_id))
            ).first()
            if exists is None:
                raise HTTPException(status_code=404, detail="incident not found")
            raise HTTPException(status_code=409, detail="incident is not open")
    return ResolveOut(id=row.id, status=row.status, resolved_at=row.resolved_at)


@router.get("/incidents/{incident_id}")
async def get_incident(
    request: Request, incident_id: int = Path(gt=0, le=2**63 - 1)
) -> IncidentDetail:
    # For this incident: the newest analysis only. Runs on the incident_id index.
    latest = (
        select(
            IncidentAnalysis.summary,
            IncidentAnalysis.probable_cause,
            IncidentAnalysis.suggested_actions,
            IncidentAnalysis.confidence,
            IncidentAnalysis.llm_model,
            IncidentAnalysis.prompt_version,
            IncidentAnalysis.created_at.label("analysis_created_at"),
        )
        .where(IncidentAnalysis.incident_id == Incident.id)
        .order_by(IncidentAnalysis.id.desc())
        .limit(1)
        .lateral("latest")
    )
    stmt = (
        select(
            Incident.id,
            Incident.service,
            Incident.environment,
            Incident.status,
            Incident.severity,
            Incident.detection_rule,
            Incident.created_at,
            Incident.resolved_at,
            Incident.resolution_notes,
            LogPattern.message_template,
            LogPattern.exception_type,
            LogPattern.http_status_code,
            latest,
        )
        .join(LogPattern, LogPattern.id == Incident.pattern_id)
        .outerjoin(latest, true())  # LEFT JOIN: no analysis yet is OK
        .where(Incident.id == incident_id)
    )
    async with request.app.state.engine.connect() as conn:
        row = (await conn.execute(stmt)).mappings().one_or_none()
    if row is None:
        raise HTTPException(status_code=404, detail="incident not found")

    analysis = None
    if row["summary"] is not None:
        analysis = AnalysisOut(
            summary=row["summary"],
            probable_cause=row["probable_cause"],
            suggested_actions=row["suggested_actions"],
            confidence=row["confidence"],
            llm_model=row["llm_model"],
            prompt_version=row["prompt_version"],
            created_at=row["analysis_created_at"],
        )
    return IncidentDetail(
        **{k: row[k] for k in IncidentDetail.model_fields if k != "analysis"},
        analysis=analysis,
    )


@router.get("/incidents")
async def list_incidents(
    request: Request,
    service: str | None = Query(default=None, max_length=100),
    environment: str | None = Query(default=None, max_length=50),
    status: Literal["open", "resolved"] | None = None,
    limit: int = Query(default=DEFAULT_LIMIT, ge=1, le=MAX_LIMIT),
    cursor: int | None = Query(default=None, gt=0, le=2**63 - 1),  # BIGINT max
) -> IncidentPage:
    # Only the columns the list shows. The embedding (1536 floats) stays in the DB.
    stmt = select(
        Incident.id,
        Incident.service,
        Incident.environment,
        Incident.status,
        Incident.severity,
        Incident.detection_rule,
        Incident.created_at,
        Incident.resolved_at,
    )
    if service is not None:
        stmt = stmt.where(Incident.service == service)
    if environment is not None:
        stmt = stmt.where(Incident.environment == environment)
    if status is not None:
        stmt = stmt.where(Incident.status == status)
    if cursor is not None:
        stmt = stmt.where(Incident.id < cursor)  # keyset: uses the primary key index
    # Ask for 1 extra row. If it comes back, there is a next page.
    stmt = stmt.order_by(Incident.id.desc()).limit(limit + 1)

    async with request.app.state.engine.connect() as conn:
        rows = (await conn.execute(stmt)).mappings().all()

    items = [IncidentSummary(**r) for r in rows[:limit]]
    next_cursor = str(items[-1].id) if len(rows) > limit else None
    return IncidentPage(items=items, next_cursor=next_cursor)
