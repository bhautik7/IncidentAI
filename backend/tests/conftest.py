import os
from collections.abc import AsyncIterator, Callable
from contextlib import AbstractAsyncContextManager, asynccontextmanager

import httpx
import pytest

from app.config import Settings
from app.main import create_app

DB_URL = os.environ.get(
    "DATABASE_URL",
    "postgresql+asyncpg://incidentiq:incidentiq@localhost:5432/incidentiq",
)
# Nothing listens on port 1. We use this URL to simulate a stopped database.
DB_DOWN_URL = "postgresql+asyncpg://incidentiq:incidentiq@127.0.0.1:1/incidentiq"

ClientFactory = Callable[..., AbstractAsyncContextManager[httpx.AsyncClient]]


@pytest.fixture
def db_url() -> str:
    return DB_URL


@pytest.fixture
def make_client() -> ClientFactory:
    """Make an HTTP client for an app that uses the given database URL."""

    @asynccontextmanager
    async def _make(
        database_url: str = DB_URL, **settings: object
    ) -> AsyncIterator[httpx.AsyncClient]:
        # _env_file=None: a local .env (API key, LLM key) must not change the tests.
        # Auth is off by default here; test_auth.py turns it on.
        settings = {"allow_unauthenticated_dev": True} | settings
        app = create_app(Settings(_env_file=None, database_url=database_url, **settings))
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            yield client
        await app.state.engine.dispose()

    return _make
