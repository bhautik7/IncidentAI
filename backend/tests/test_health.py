import uuid

from sqlalchemy import text

from app.config import Settings
from app.db import make_engine
from tests.conftest import DB_DOWN_URL


async def test_livez_returns_200_when_database_is_down(make_client) -> None:
    async with make_client(DB_DOWN_URL) as client:
        response = await client.get("/livez")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


async def test_readyz_returns_503_when_database_is_down(make_client) -> None:
    async with make_client(DB_DOWN_URL) as client:
        response = await client.get("/readyz")
    assert response.status_code == 503
    assert response.json()["checks"]["database"] == "error"


async def test_readyz_returns_200_when_database_is_up_and_at_migration_head(
    make_client,
) -> None:
    async with make_client() as client:
        response = await client.get("/readyz")
    assert response.status_code == 200
    assert response.json() == {
        "status": "ok",
        "checks": {"database": "ok", "migrations": "ok"},
    }


async def test_readyz_returns_503_when_database_revision_is_not_head(
    make_client, db_url: str
) -> None:
    # `alembic upgrade head` can run before the tests (CI does this), so the
    # table can exist already. Keep its rows and put them back at the end.
    engine = make_engine(Settings(database_url=db_url))
    async with engine.begin() as conn:
        await conn.execute(
            text("CREATE TABLE IF NOT EXISTS alembic_version (version_num VARCHAR(32) NOT NULL)")
        )
        saved = (await conn.execute(text("SELECT version_num FROM alembic_version"))).all()
        await conn.execute(text("DELETE FROM alembic_version"))
        await conn.execute(text("INSERT INTO alembic_version VALUES ('not_a_real_revision')"))
    try:
        async with make_client() as client:
            response = await client.get("/readyz")
        assert response.status_code == 503
        assert response.json()["checks"]["migrations"] == "error"
    finally:
        async with engine.begin() as conn:
            await conn.execute(text("DELETE FROM alembic_version"))
            for (version_num,) in saved:
                await conn.execute(
                    text("INSERT INTO alembic_version VALUES (:v)"), {"v": version_num}
                )
        await engine.dispose()


async def test_each_response_has_a_new_x_request_id(make_client) -> None:
    async with make_client(DB_DOWN_URL) as client:
        first = await client.get("/livez")
        second = await client.get("/livez")
    first_id = first.headers["X-Request-ID"]
    assert uuid.UUID(first_id)
    assert first_id != second.headers["X-Request-ID"]


async def test_valid_incoming_x_request_id_is_kept(make_client) -> None:
    async with make_client(DB_DOWN_URL) as client:
        response = await client.get("/livez", headers={"X-Request-ID": "trace-abc_123"})
    assert response.headers["X-Request-ID"] == "trace-abc_123"


async def test_unsafe_incoming_x_request_id_is_replaced(make_client) -> None:
    unsafe = "bad id with spaces" + "x" * 200
    async with make_client(DB_DOWN_URL) as client:
        response = await client.get("/livez", headers={"X-Request-ID": unsafe})
    assert response.headers["X-Request-ID"] != unsafe
    assert uuid.UUID(response.headers["X-Request-ID"])
