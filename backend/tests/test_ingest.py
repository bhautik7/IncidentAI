import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import create_async_engine

from app.models import LogPattern


async def test_batch_groups_lines_into_patterns(make_client, db_url):
    service = f"test-{uuid.uuid4().hex[:8]}"  # new name each run, so old rows do not matter
    body = {
        "service": service,
        "environment": "prod",
        "lines": ["User 1 failed", "User 2 failed", "Disk full"],
    }

    async with make_client() as client:
        r = await client.post("/api/v1/logs/batch", json=body)
        await client.post("/api/v1/logs/batch", json=body)  # same batch again

    assert r.status_code == 202
    assert r.json() == {"accepted": 3, "patterns": 2}

    engine = create_async_engine(db_url)
    async with engine.connect() as conn:
        rows = await conn.execute(
            select(LogPattern.message_template, LogPattern.occurrence_count).where(
                LogPattern.service == service
            )
        )
        result = sorted(tuple(row) for row in rows)
    await engine.dispose()
    assert result == [("Disk full", 2), ("User {NUM} failed", 4)]
