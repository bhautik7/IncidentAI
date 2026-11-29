import asyncio
import json

import httpx

from app.file_selector import make_chooser
from app.gitdiff import fetch_commit_diff


def file(name: str, lines: int) -> dict:
    patch = "\n".join(f"+line {i}" for i in range(lines))
    return {
        "filename": name,
        "status": "modified",
        "additions": lines,
        "deletions": 0,
        "patch": patch,
    }


def github(files: list[dict]) -> httpx.AsyncClient:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"sha": "abc1234", "files": files})

    return httpx.AsyncClient(
        base_url="https://api.github.com", transport=httpx.MockTransport(handler)
    )


class Chooser:
    """Fake pass 1: returns fixed names and records what it got."""

    def __init__(self, names: list[str]) -> None:
        self.names = names
        self.calls: list[list[dict]] = []

    async def __call__(self, summaries: list[dict]) -> list[str]:
        self.calls.append(summaries)
        return self.names


BIG = [file(f"app/a{i}.py", 50) for i in range(10)] + [file("app/payments/retry.py", 50)]


async def test_chosen_file_is_kept_even_if_last():
    chooser = Chooser(["app/payments/retry.py"])
    async with github(BIG) as client:
        diff = await fetch_commit_diff(
            client, "bhautik7/demo", "abc1234", max_lines=100, choose=chooser
        )
    names = [f["filename"] for f in diff["files"]]
    assert names[0] == "app/payments/retry.py"
    assert diff["selected_by"] == "llm"
    assert "patch" not in chooser.calls[0][0]  # pass 1 sends no patches


async def test_small_diff_does_not_call_chooser():
    chooser = Chooser(["app/a0.py"])
    async with github([file("app/a0.py", 5)]) as client:
        diff = await fetch_commit_diff(client, "bhautik7/demo", "abc1234", choose=chooser)
    assert chooser.calls == []
    assert diff["selected_by"] == "order"


async def test_unknown_names_are_ignored():
    chooser = Chooser(["app/invented.py"])
    async with github(BIG) as client:
        diff = await fetch_commit_diff(
            client, "bhautik7/demo", "abc1234", max_lines=100, choose=chooser
        )
    assert diff["files"][0]["filename"] == "app/a0.py"
    assert diff["selected_by"] == "order"


async def test_chooser_error_keeps_github_order():
    async def broken(summaries):
        raise RuntimeError("LLM down")

    async with github(BIG) as client:
        diff = await fetch_commit_diff(
            client, "bhautik7/demo", "abc1234", max_lines=100, choose=broken
        )
    assert diff["files"][0]["filename"] == "app/a0.py"
    assert diff["selected_by"] == "order"


class FakeLLM:
    model = "fake-1"

    def __init__(self, reply: str, delay: float = 0.0) -> None:
        self.reply = reply
        self.delay = delay

    async def complete(self, system: str, user: str) -> str:
        await asyncio.sleep(self.delay)
        return self.reply


async def test_make_chooser_reads_llm_json():
    choose = make_chooser(
        FakeLLM(json.dumps({"files": ["b.py"]})),
        "payments",
        "DB timeout after {NUM} ms",
        llm_timeout=1,
    )
    assert await choose([{"filename": "a.py"}, {"filename": "b.py"}]) == ["b.py"]


async def test_make_chooser_returns_empty_on_timeout():
    choose = make_chooser(FakeLLM("{}", delay=2), "payments", "x", llm_timeout=0.1)
    assert await choose([{"filename": "a.py"}]) == []
