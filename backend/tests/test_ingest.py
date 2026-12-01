import json
import uuid

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import create_async_engine

from app.middleware import BodySizeLimitMiddleware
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


@pytest.mark.parametrize(
    "change",
    [
        {"lines": ["x" * 16_385]},  # one line too long
        {"lines": [""]},
        {"service": ""},
        {"environment": ""},
        {"environment": "diagnose"},  # only POST /diagnose writes there
        {"environment": "Diagnose"},
    ],
)
async def test_bad_batch_gives_422(make_client, change):
    body = {"service": "s", "environment": "prod", "lines": ["ok"]} | change
    async with make_client() as client:
        r = await client.post("/api/v1/logs/batch", json=body)
    assert r.status_code == 422


async def test_big_body_gives_413_before_parsing(make_client):
    body = json.dumps({"service": "s", "environment": "prod", "lines": ["x" * 2000]})
    async with make_client(max_body_bytes=1024) as client:
        r = await client.post(
            "/api/v1/logs/batch", content=body, headers={"Content-Type": "application/json"}
        )
    assert r.status_code == 413
    assert "X-Request-ID" in r.headers


async def test_chunked_big_body_gives_413(make_client):
    async def chunks():
        yield b'{"service": "s", "environment": "prod", "lines": ["'
        for _ in range(10):
            yield b"x" * 200
        yield b'"]}'

    async with make_client(max_body_bytes=1024) as client:
        r = await client.post(
            "/api/v1/logs/batch", content=chunks(), headers={"Content-Type": "application/json"}
        )
    assert r.status_code == 413


async def test_unicode_digit_length_gives_400_not_500():
    """'\u00b2'.isdigit() is True, but int() fails. Raw ASGI: httpx cannot send it."""

    async def app(scope, receive, send):
        raise AssertionError("the app must not run")

    sent = []

    async def receive():
        return {"type": "http.request", "body": b"", "more_body": False}

    async def send(message):
        sent.append(message)

    scope = {
        "type": "http",
        "method": "POST",
        "path": "/api/v1/logs/batch",
        "headers": [(b"content-length", "\u00b2".encode())],
    }
    await BodySizeLimitMiddleware(app, max_bytes=1024)(scope, receive, send)
    assert sent[0]["status"] == 400
