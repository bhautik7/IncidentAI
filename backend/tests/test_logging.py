import io
import json
import logging

from app.logs import configure_logging
from tests.conftest import DB_DOWN_URL


async def test_each_log_line_is_json_with_the_request_id(make_client) -> None:
    stream = io.StringIO()
    configure_logging("INFO", stream=stream)

    async with make_client(DB_DOWN_URL) as client:
        await client.get("/livez", headers={"X-Request-ID": "req-42"})

    lines = [line for line in stream.getvalue().splitlines() if line]
    assert lines, "the request wrote no log line"
    records = [json.loads(line) for line in lines]
    finished = [r for r in records if r["message"] == "request finished"]
    assert len(finished) == 1
    assert finished[0]["request_id"] == "req-42"
    assert finished[0]["path"] == "/livez"
    assert finished[0]["status_code"] == 200
    assert {"timestamp", "level", "logger", "duration_ms"} <= finished[0].keys()


def test_log_line_outside_a_request_has_null_request_id() -> None:
    stream = io.StringIO()
    configure_logging("INFO", stream=stream)

    logging.getLogger("app.test").info("hello")

    record = json.loads(stream.getvalue().splitlines()[-1])
    assert record["message"] == "hello"
    assert record["request_id"] is None
