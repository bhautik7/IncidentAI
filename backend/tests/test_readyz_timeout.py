import asyncio
import time

import httpx

from app.config import Settings
from app.main import create_app


async def test_readyz_gives_503_quickly_when_database_hangs() -> None:
    # A TCP server that accepts connections and then never answers.
    async def hang(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        await asyncio.sleep(60)

    server = await asyncio.start_server(hang, "127.0.0.1", 0)
    port = server.sockets[0].getsockname()[1]
    settings = Settings(
        database_url=f"postgresql+asyncpg://u:p@127.0.0.1:{port}/db",
        db_connect_timeout_seconds=5.0,
        readyz_timeout_seconds=0.3,
    )
    app = create_app(settings)
    transport = httpx.ASGITransport(app=app)
    try:
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            start = time.perf_counter()
            response = await client.get("/readyz")
            elapsed = time.perf_counter() - start
    finally:
        server.close()
        await app.state.engine.dispose()

    assert response.status_code == 503
    assert elapsed < 1.0
