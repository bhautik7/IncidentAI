import io
import json

import httpx

from app.config import Settings
from app.logs import configure_logging
from app.main import create_app
from tests.conftest import DB_DOWN_URL


async def test_unhandled_error_gives_500_with_request_id_and_logs_it() -> None:
    stream = io.StringIO()
    configure_logging("INFO", stream=stream)

    app = create_app(Settings(database_url=DB_DOWN_URL))

    @app.get("/boom")
    async def boom() -> None:
        raise RuntimeError("something broke")

    transport = httpx.ASGITransport(app=app, raise_app_exceptions=False)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        response = await client.get("/boom", headers={"X-Request-ID": "req-500"})
    await app.state.engine.dispose()

    assert response.status_code == 500
    assert response.headers["X-Request-ID"] == "req-500"
    assert "something broke" not in response.text  # do not show internals to clients

    records = [json.loads(line) for line in stream.getvalue().splitlines() if line]
    errors = [r for r in records if r["level"] == "ERROR"]
    assert len(errors) == 1
    assert errors[0]["request_id"] == "req-500"
    assert "RuntimeError: something broke" in errors[0]["exception"]
