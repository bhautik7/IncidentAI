import asyncio
import os

import pytest
from sqlalchemy import insert
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import create_async_engine

from app.models import Incident, LogPattern

DB_URL = os.environ.get(
    "DATABASE_URL",
    "postgresql+asyncpg://incidentiq:incidentiq@localhost:5432/incidentiq",
)


def incident_row(pattern_id: int, status: str) -> dict:
    return {
        "service": "pay",
        "environment": "prod",
        "pattern_id": pattern_id,
        "status": status,
        "severity": "High",
        "detection_rule": "test",
        "dedupe_key": "pay|prod|abc",
        "reopened_count": 0,
    }


async def insert_two_incidents(status: str) -> None:
    engine = create_async_engine(DB_URL)
    try:
        async with engine.connect() as conn:
            trans = await conn.begin()
            try:
                result = await conn.execute(
                    insert(LogPattern)
                    .values(
                        service="pay",
                        environment="prod",
                        fingerprint=f"test-{status}",
                        message_template="x",
                        occurrence_count=0,
                    )
                    .returning(LogPattern.id)
                )
                pattern_id = result.scalar_one()
                await conn.execute(insert(Incident).values(incident_row(pattern_id, status)))
                await conn.execute(insert(Incident).values(incident_row(pattern_id, status)))
            finally:
                await trans.rollback()
    finally:
        await engine.dispose()


def test_two_open_incidents_with_same_key_fail():
    with pytest.raises(IntegrityError):
        asyncio.run(insert_two_incidents("open"))


def test_two_resolved_incidents_with_same_key_are_allowed():
    asyncio.run(insert_two_incidents("resolved"))
