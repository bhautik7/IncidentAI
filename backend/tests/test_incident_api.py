import uuid

import pytest
from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import create_async_engine

from app.models import AnalysisJob, Incident, IncidentAnalysis, LogPattern

PASTE = "\n".join(["ERROR DB timeout after 3000 ms"] * 3 + ["INFO health check ok"])


@pytest.fixture
async def service(db_url) -> str:
    """Make 3 incidents for a new service: 2 open, 1 resolved."""
    name = f"test-{uuid.uuid4().hex[:8]}"
    engine = create_async_engine(db_url)
    async with engine.begin() as conn:
        pattern_id = (
            await conn.execute(
                insert(LogPattern)
                .values(
                    service=name,
                    environment="prod",
                    fingerprint=uuid.uuid4().hex,
                    message_template="DB timeout after {NUM} ms",
                )
                .returning(LogPattern.id)
            )
        ).scalar_one()
        for i, status in enumerate(["open", "open", "resolved"]):
            await conn.execute(
                insert(Incident).values(
                    service=name,
                    environment="prod",
                    pattern_id=pattern_id,
                    status=status,
                    severity="high",
                    detection_rule="new_error",
                    dedupe_key=f"{name}:{i}",
                )
            )
    await engine.dispose()
    return name


async def test_list_filters_by_service_and_status(make_client, service):
    async with make_client() as client:
        r = await client.get("/api/v1/incidents", params={"service": service, "status": "open"})
    assert r.status_code == 200
    items = r.json()["items"]
    assert len(items) == 2
    assert all(i["status"] == "open" and i["service"] == service for i in items)
    assert items[0]["id"] > items[1]["id"]  # newest first


async def test_cursor_pages_have_no_gaps_or_repeats(make_client, service):
    seen: list[int] = []
    cursor = None
    async with make_client() as client:
        for _ in range(5):
            params = {"service": service, "limit": 2}
            if cursor:
                params["cursor"] = cursor
            body = (await client.get("/api/v1/incidents", params=params)).json()
            seen += [i["id"] for i in body["items"]]
            cursor = body["next_cursor"]
            if cursor is None:
                break
    assert len(seen) == 3
    assert len(set(seen)) == 3


@pytest.mark.parametrize(
    "params",
    [{"limit": 0}, {"limit": 101}, {"status": "bad"}, {"cursor": "-1"}, {"cursor": str(2**63)}],
)
async def test_bad_params_give_422(make_client, params):
    async with make_client() as client:
        r = await client.get("/api/v1/incidents", params=params)
    assert r.status_code == 422


async def first_incident_id(db_url: str, service: str) -> int:
    engine = create_async_engine(db_url)
    async with engine.connect() as conn:
        incident_id = (
            await conn.execute(
                select(Incident.id)
                .where(Incident.service == service)
                .order_by(Incident.id)
                .limit(1)
            )
        ).scalar_one()
    await engine.dispose()
    return incident_id


async def test_detail_without_analysis(make_client, db_url, service):
    incident_id = await first_incident_id(db_url, service)
    async with make_client() as client:
        r = await client.get(f"/api/v1/incidents/{incident_id}")
    assert r.status_code == 200
    body = r.json()
    assert body["message_template"] == "DB timeout after {NUM} ms"
    assert body["analysis"] is None


async def test_detail_shows_latest_analysis(make_client, db_url, service):
    incident_id = await first_incident_id(db_url, service)
    engine = create_async_engine(db_url)
    async with engine.begin() as conn:
        for cause in ["old cause", "new cause"]:
            await conn.execute(
                insert(IncidentAnalysis).values(
                    incident_id=incident_id,
                    prompt_version="narrator-v1",
                    summary="s",
                    probable_cause=cause,
                    suggested_actions=["Roll back."],
                    confidence="High",
                    evidence={"secret": "x"},
                    llm_model="fake-1",
                )
            )
    await engine.dispose()

    async with make_client() as client:
        body = (await client.get(f"/api/v1/incidents/{incident_id}")).json()
    assert body["analysis"]["probable_cause"] == "new cause"
    assert body["analysis"]["confidence"] == "High"


async def test_unknown_incident_gives_404(make_client):
    async with make_client() as client:
        r = await client.get("/api/v1/incidents/999999999")
    assert r.status_code == 404


async def test_resolve_saves_notes(make_client, db_url, service):
    incident_id = await first_incident_id(db_url, service)
    async with make_client() as client:
        r = await client.post(
            f"/api/v1/incidents/{incident_id}/resolve",
            json={"resolution_notes": "Rolled back abc1234."},
        )
        assert r.status_code == 200
        body = (await client.get(f"/api/v1/incidents/{incident_id}")).json()
    assert body["status"] == "resolved"
    assert body["resolved_at"] is not None
    assert body["resolution_notes"] == "Rolled back abc1234."


async def test_resolve_twice_gives_409(make_client, db_url, service):
    incident_id = await first_incident_id(db_url, service)
    async with make_client() as client:
        first = await client.post(
            f"/api/v1/incidents/{incident_id}/resolve", json={"resolution_notes": "fix 1"}
        )
        second = await client.post(
            f"/api/v1/incidents/{incident_id}/resolve", json={"resolution_notes": "fix 2"}
        )
    assert first.status_code == 200
    assert second.status_code == 409


async def test_resolve_unknown_gives_404(make_client):
    async with make_client() as client:
        r = await client.post("/api/v1/incidents/999999999/resolve", json={"resolution_notes": "x"})
    assert r.status_code == 404


@pytest.mark.parametrize("notes", ["", "   ", "x" * 5001])
async def test_resolve_bad_notes_give_422(make_client, db_url, service, notes):
    incident_id = await first_incident_id(db_url, service)
    async with make_client() as client:
        r = await client.post(
            f"/api/v1/incidents/{incident_id}/resolve", json={"resolution_notes": notes}
        )
    assert r.status_code == 422


async def test_diagnose_makes_incident_and_job(make_client, db_url):
    name = f"test-{uuid.uuid4().hex[:8]}"
    async with make_client() as client:
        r = await client.post("/api/v1/diagnose", json={"service": name, "text": PASTE})
        assert r.status_code == 202
        incident_id = r.json()["incident_id"]
        body = (await client.get(f"/api/v1/incidents/{incident_id}")).json()
    assert body["environment"] == "diagnose"
    assert body["detection_rule"] == "manual"
    assert "DB timeout" in body["message_template"]  # the most common line wins

    engine = create_async_engine(db_url)
    async with engine.connect() as conn:
        jobs = (
            await conn.execute(
                select(func.count())
                .select_from(AnalysisJob)
                .where(AnalysisJob.incident_id == incident_id)
            )
        ).scalar_one()
    await engine.dispose()
    assert jobs == 1


async def test_same_paste_twice_gives_one_incident_and_one_job(make_client, db_url):
    name = f"test-{uuid.uuid4().hex[:8]}"
    async with make_client() as client:
        first = await client.post("/api/v1/diagnose", json={"service": name, "text": PASTE})
        second = await client.post("/api/v1/diagnose", json={"service": name, "text": PASTE})
    incident_id = first.json()["incident_id"]
    assert second.json()["incident_id"] == incident_id

    engine = create_async_engine(db_url)
    async with engine.connect() as conn:
        jobs = (
            await conn.execute(
                select(func.count())
                .select_from(AnalysisJob)
                .where(AnalysisJob.incident_id == incident_id)
            )
        ).scalar_one()
    await engine.dispose()
    assert jobs == 1


@pytest.mark.parametrize("text", ["", "  \n \n", "x" * 200_001])
async def test_diagnose_bad_text_gives_422(make_client, text):
    async with make_client() as client:
        r = await client.post("/api/v1/diagnose", json={"service": "payments", "text": text})
    assert r.status_code == 422
