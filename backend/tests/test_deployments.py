import uuid

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import create_async_engine

from app.models import Deployment


def body(service: str, **extra) -> dict:
    return {
        "service": service,
        "environment": "prod",
        "commit_sha": "a1b2c3d4e5f6",
        "version": "1.4.0",
        "repo_full_name": "bhautik7/demo-app",
        **extra,
    }


async def test_same_deploy_twice_gives_one_row(make_client, db_url):
    service = f"test-{uuid.uuid4().hex[:8]}"
    async with make_client() as client:
        first = await client.post(
            "/api/v1/deployments", json=body(service, repo_full_name=f"bhautik7/{service}")
        )
        second = await client.post(
            "/api/v1/deployments", json=body(service, repo_full_name=f"bhautik7/{service}")
        )

    assert first.status_code == 201
    assert second.status_code == 200
    assert first.json()["id"] == second.json()["id"]

    engine = create_async_engine(db_url)
    async with engine.connect() as conn:
        n = (
            await conn.execute(
                select(func.count()).select_from(Deployment).where(Deployment.service == service)
            )
        ).scalar_one()
    await engine.dispose()
    assert n == 1


async def test_bad_input_is_rejected(make_client):
    async with make_client() as client:
        bad_sha = await client.post("/api/v1/deployments", json=body("x", commit_sha="not-a-sha!"))
        bad_repo = await client.post(
            "/api/v1/deployments", json=body("x", repo_full_name="no-slash")
        )
    assert bad_sha.status_code == 422
    assert bad_repo.status_code == 422
