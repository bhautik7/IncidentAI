import json
import uuid

import httpx
import pytest
from pydantic import SecretStr
from sqlalchemy import insert, select
from sqlalchemy.ext.asyncio import create_async_engine

from app.config import Settings
from app.models import Incident, LogPattern
from app.slack import build_card, notify


def test_card_has_service_summary_and_confidence():
    card = build_card(
        incident_id=7,
        service="payments",
        environment="prod",
        summary="DB pool too small",
        probable_cause="pool_size 20 -> 2",
        confidence="High",
        base_url="https://incidentai.example.com",
    )
    text = str(card)
    assert "payments" in text
    assert "DB pool too small" in text
    assert "High" in text
    assert "https://incidentai.example.com/incidents/7" in text


def test_card_cuts_long_text():
    card = build_card(
        incident_id=1,
        service="s",
        environment="prod",
        summary="x" * 10_000,
        probable_cause="y",
        confidence="Low",
        base_url="",
    )
    assert len(str(card)) < 4000  # Slack rejects very long blocks


SETTINGS = Settings(slack_webhook_url=SecretStr("https://hooks.slack.test/T/B/x"))


@pytest.fixture
async def engine(db_url):
    eng = create_async_engine(db_url)
    yield eng
    await eng.dispose()


async def new_incident(engine, environment: str = "prod") -> int:
    name = f"test-{uuid.uuid4().hex[:8]}"
    async with engine.begin() as conn:
        pattern_id = (
            await conn.execute(
                insert(LogPattern)
                .values(
                    service=name,
                    environment=environment,
                    fingerprint=uuid.uuid4().hex,
                    message_template="DB timeout",
                )
                .returning(LogPattern.id)
            )
        ).scalar_one()
        return (
            await conn.execute(
                insert(Incident)
                .values(
                    service=name,
                    environment=environment,
                    pattern_id=pattern_id,
                    severity="high",
                    detection_rule="spike",
                    dedupe_key=name,
                )
                .returning(Incident.id)
            )
        ).scalar_one()


def slack(status: int, calls: list) -> httpx.AsyncClient:
    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        return httpx.Response(status)

    return httpx.AsyncClient(transport=httpx.MockTransport(handler))


async def run(engine, http, incident_id, settings=SETTINGS, environment="prod"):
    return await notify(
        engine,
        http,
        settings,
        incident_id=incident_id,
        service="payments",
        environment=environment,
        summary="s",
        probable_cause="c",
        confidence="High",
    )


async def notified_at(engine, incident_id):
    async with engine.connect() as conn:
        return (
            await conn.execute(select(Incident.notified_at).where(Incident.id == incident_id))
        ).scalar_one()


async def test_posts_once_only(engine):
    incident_id, calls = await new_incident(engine), []
    async with slack(200, calls) as http:
        assert await run(engine, http, incident_id) is True
        assert await run(engine, http, incident_id) is False  # a retry
    assert len(calls) == 1
    assert await notified_at(engine, incident_id) is not None


async def test_failed_post_gives_back_the_claim(engine):
    incident_id, calls = await new_incident(engine), []
    async with slack(500, calls) as http:
        assert await run(engine, http, incident_id) is False
    assert await notified_at(engine, incident_id) is None  # a retry can post
    async with slack(200, calls) as http:
        assert await run(engine, http, incident_id) is True


async def test_no_webhook_means_no_post(engine):
    incident_id, calls = await new_incident(engine), []
    async with slack(200, calls) as http:
        assert await run(engine, http, incident_id, settings=Settings()) is False
    assert calls == []


async def test_diagnose_is_never_posted(engine):
    incident_id, calls = await new_incident(engine, "diagnose"), []
    async with slack(200, calls) as http:
        assert await run(engine, http, incident_id, environment="diagnose") is False
    assert calls == []


def test_card_escapes_mrkdwn():
    card = build_card(
        incident_id=1,
        service="s",
        environment="prod",
        summary="<!channel> see <https://evil.test|here> & more",
        probable_cause="a > b",
        confidence="Low",
        base_url="",
    )
    text = json.dumps(card)
    assert "<!channel>" not in text
    assert "<https://evil.test" not in text
    assert "&lt;!channel&gt;" in text
    assert "&amp; more" in text


def test_card_has_no_link_without_base_url():
    card = build_card(
        incident_id=7,
        service="s",
        environment="prod",
        summary="x",
        probable_cause="y",
        confidence="Low",
        base_url="",
    )
    assert "Open incident" not in json.dumps(card)


async def test_db_error_in_claim_never_raises():
    class BrokenEngine:
        def begin(self):
            raise ConnectionError("db down")

    calls = []
    async with slack(200, calls) as http:
        assert await run(BrokenEngine(), http, 1) is False
    assert calls == []
