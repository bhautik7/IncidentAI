from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from sqlalchemy import case, func, literal_column, select, text
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncConnection

from app.models import AnalysisJob, Deployment, Incident, PatternMinuteCount

WINDOW_MINUTES = 5
BASELINE_MINUTES = 60
DEPLOY_WINDOW = timedelta(minutes=30)
COOLDOWN = timedelta(minutes=10)
DEPLOY_MIN_COUNT = 5
COUNT_THRESHOLD = 25
SPIKE_FACTOR = 5
SPIKE_MIN_COUNT = 10
SEVERITY_RANK = {"Low": 0, "Medium": 1, "High": 2, "Critical": 3}
SKIP_ENVIRONMENTS = {"diagnose"}


@dataclass(frozen=True)
class PatternHit:
    pattern_id: int
    fingerprint: str
    first_seen_at: datetime


@dataclass(frozen=True)
class Decision:
    rule: str
    severity: str


def count_severity(count: int) -> str:
    if count >= 250:
        return "Critical"
    if count >= 100:
        return "High"
    return "Medium"


def decide(recent: int, baseline: int, new_after_deploy: bool) -> Decision | None:
    """Pure function. Check all rules. The highest severity wins; a tie keeps rule order."""
    hits = []
    if new_after_deploy and recent >= DEPLOY_MIN_COUNT:
        hits.append(Decision("new_error_after_deploy", "Critical"))
    if recent >= COUNT_THRESHOLD:
        hits.append(Decision("count_threshold", count_severity(recent)))
    # A spike needs a baseline. New patterns are covered by the other two rules.
    if baseline > 0 and recent >= SPIKE_MIN_COUNT:
        if recent / WINDOW_MINUTES >= SPIKE_FACTOR * baseline / BASELINE_MINUTES:
            hits.append(Decision("rate_spike", "High"))
    return max(hits, key=lambda d: SEVERITY_RANK[d.severity], default=None)


def _rank(col):
    return case(SEVERITY_RANK, value=col, else_=0)


async def check_patterns(
    conn: AsyncConnection, service: str, environment: str, hits: list[PatternHit], minute: datetime
) -> None:
    if environment in SKIP_ENVIRONMENTS or not hits:
        return
    ids = [h.pattern_id for h in hits]
    keys = {h.pattern_id: f"{service}|{environment}|{h.fingerprint}" for h in hits}
    recent_start = minute - timedelta(minutes=WINDOW_MINUTES - 1)  # 5 buckets with the current one
    baseline_start = recent_start - timedelta(minutes=BASELINE_MINUTES)

    # Query 1: recent and baseline counts for ALL patterns of the batch.
    bucket = PatternMinuteCount.minute_bucket
    rows = await conn.execute(
        select(
            PatternMinuteCount.pattern_id,
            func.coalesce(func.sum(PatternMinuteCount.count).filter(bucket >= recent_start), 0),
            func.coalesce(func.sum(PatternMinuteCount.count).filter(bucket < recent_start), 0),
        )
        .where(PatternMinuteCount.pattern_id.in_(ids), bucket >= baseline_start)
        .group_by(PatternMinuteCount.pattern_id)
    )
    stats = {pid: (recent, baseline) for pid, recent, baseline in rows}

    # Query 2: the latest deploy of this service in the last 30 minutes.
    deploy = (
        await conn.execute(
            select(Deployment.id, Deployment.deployed_at)
            .where(
                Deployment.service == service,
                Deployment.environment == environment,
                Deployment.deployed_at >= minute - DEPLOY_WINDOW,
            )
            .order_by(Deployment.deployed_at.desc())
            .limit(1)
        )
    ).first()

    # Query 3: keys that are in cooldown.
    cooling = set(
        (
            await conn.execute(
                select(Incident.dedupe_key).where(
                    Incident.dedupe_key.in_(list(keys.values())),
                    Incident.status == "resolved",
                    Incident.resolved_at >= datetime.now(UTC) - COOLDOWN,
                )
            )
        ).scalars()
    )

    # Sorted keys: the same lock order in every batch, so no deadlocks.
    for hit in sorted(hits, key=lambda h: keys[h.pattern_id]):
        key = keys[hit.pattern_id]
        if key in cooling:
            continue
        recent, baseline = stats.get(hit.pattern_id, (0, 0))
        new_after_deploy = deploy is not None and hit.first_seen_at >= deploy.deployed_at
        decision = decide(recent, baseline, new_after_deploy)
        if decision is None:
            continue
        deployment_id = deploy.id if new_after_deploy else None
        await open_or_upgrade(
            conn, service, environment, hit.pattern_id, key, decision, deployment_id
        )


async def open_or_upgrade(
    conn: AsyncConnection,
    service: str,
    environment: str,
    pattern_id: int,
    key: str,
    decision: Decision,
    deployment_id: int | None,
) -> None:
    stmt = insert(Incident).values(
        service=service,
        environment=environment,
        pattern_id=pattern_id,
        status="open",
        severity=decision.severity,
        detection_rule=decision.rule,
        dedupe_key=key,
        suspected_deployment_id=deployment_id,
    )
    stmt = stmt.on_conflict_do_update(
        index_elements=["dedupe_key"],
        index_where=text("status = 'open'"),  # the partial unique index
        set_={"severity": stmt.excluded.severity, "detection_rule": stmt.excluded.detection_rule},
        where=_rank(Incident.severity) < _rank(stmt.excluded.severity),  # only upgrade
    ).returning(Incident.id, literal_column("(xmax = 0)").label("inserted"))
    row = (await conn.execute(stmt)).first()
    # xmax = 0 means a new row. Only a new incident gets a job.
    if row is not None and row.inserted:
        await conn.execute(insert(AnalysisJob).values(incident_id=row.id))
