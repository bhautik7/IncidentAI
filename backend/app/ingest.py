from datetime import UTC, datetime
from typing import Annotated

from fastapi import APIRouter, Request
from pydantic import BaseModel, Field, StringConstraints, field_validator
from sqlalchemy import func
from sqlalchemy.dialects.postgresql import insert

from app.models import LogPattern, PatternMinuteCount, RawLogSample
from app.normalizer import fingerprint, normalize
from app.rules import PatternHit, check_patterns

router = APIRouter(prefix="/api/v1")


MAX_LINE_CHARS = 16_384  # one log line; longer lines are cut by the shipper, not by us
MAX_LINES = 1000
RESERVED_ENVIRONMENTS = {"diagnose"}  # only POST /diagnose writes there

LogLine = Annotated[str, StringConstraints(min_length=1, max_length=MAX_LINE_CHARS)]


class LogBatch(BaseModel):
    service: str = Field(min_length=1, max_length=100)
    environment: str = Field(min_length=1, max_length=50)
    lines: list[LogLine] = Field(min_length=1, max_length=MAX_LINES)

    @field_validator("environment")
    @classmethod
    def not_reserved(cls, v: str) -> str:
        if v.lower() in RESERVED_ENVIRONMENTS:
            raise ValueError(f"environment {v!r} is reserved")
        return v


@router.post("/logs/batch", status_code=202)
async def ingest_logs(batch: LogBatch, request: Request) -> dict:
    now = datetime.now(UTC)
    minute = now.replace(second=0, microsecond=0)

    # 1. Group the lines by fingerprint in Python: one DB write per pattern, not per line.
    groups: dict[str, tuple] = {}
    hits: list[PatternHit] = []
    for line in batch.lines:
        n = normalize(line)
        fp = fingerprint(batch.service, batch.environment, n)
        count = groups[fp][1] + 1 if fp in groups else 1
        groups[fp] = (n, count)

    # 2. One transaction. Sorted order stops deadlocks between two batches.
    async with request.app.state.engine.begin() as conn:
        for fp in sorted(groups):
            n, count = groups[fp]
            pattern = (
                insert(LogPattern)
                .values(
                    service=batch.service,
                    environment=batch.environment,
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
                .returning(LogPattern.id, LogPattern.first_seen_at)
            )
            pattern_id, first_seen_at = (await conn.execute(pattern)).one()
            hits.append(PatternHit(pattern_id, fp, first_seen_at))

            minute_count = (
                insert(PatternMinuteCount)
                .values(
                    pattern_id=pattern_id,
                    minute_bucket=minute,
                    count=count,
                )
                .on_conflict_do_update(
                    index_elements=["pattern_id", "minute_bucket"],
                    set_={"count": PatternMinuteCount.count + count},
                )
            )
            await conn.execute(minute_count)

            await conn.execute(
                insert(RawLogSample).values(
                    pattern_id=pattern_id,
                    masked_sample=n.masked,
                    occurred_at=now,
                )
            )
        await check_patterns(conn, batch.service, batch.environment, hits, minute)

    return {"accepted": len(batch.lines), "patterns": len(groups)}
