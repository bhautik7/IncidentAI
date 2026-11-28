import httpx
import pytest

from app.gitdiff import MAX_FILES, MAX_LINES, fetch_commit_diff


def mock_client(payload, status=200, seen=None) -> httpx.AsyncClient:
    def handler(request: httpx.Request) -> httpx.Response:
        if seen is not None:
            seen.append(request)
        return httpx.Response(status, json=payload)

    return httpx.AsyncClient(
        transport=httpx.MockTransport(handler), base_url="https://api.github.com"
    )


def file(name: str, lines: int) -> dict:
    return {
        "filename": name,
        "status": "modified",
        "additions": lines,
        "deletions": 0,
        "patch": "+line\n" * lines,
    }


async def test_lockfiles_skipped_and_caps_applied():
    files = [file("poetry.lock", 500)] + [file(f"app/f{i}.py", 20) for i in range(30)]
    seen: list[httpx.Request] = []
    async with mock_client({"sha": "abc1234", "files": files}, seen=seen) as client:
        diff = await fetch_commit_diff(client, "bhautik7/demo", "abc1234", token="t")

    names = [f["filename"] for f in diff["files"]]
    assert "poetry.lock" not in names
    assert len(names) <= MAX_FILES
    assert sum(len(f["patch"].splitlines()) for f in diff["files"]) <= MAX_LINES
    assert diff["truncated"] is True
    assert len(diff["omitted_files"]) + len(names) == 30
    assert seen[0].url.path == "/repos/bhautik7/demo/commits/abc1234"
    assert seen[0].headers["Authorization"] == "Bearer t"


async def test_caps_can_be_configured():
    files = [file(f"app/f{i}.py", 50) for i in range(10)]
    async with mock_client({"sha": "abc1234", "files": files}) as client:
        diff = await fetch_commit_diff(
            client, "bhautik7/demo", "abc1234", max_files=3, max_lines=1000, max_lines_per_file=50
        )
    assert len(diff["files"]) == 3
    assert len(diff["omitted_files"]) == 7


async def test_small_diff_is_not_truncated():
    async with mock_client({"sha": "abc1234", "files": [file("app/a.py", 3)]}) as client:
        diff = await fetch_commit_diff(client, "bhautik7/demo", "abc1234")
    assert [f["filename"] for f in diff["files"]] == ["app/a.py"]
    assert diff["truncated"] is False


@pytest.mark.parametrize(
    "repo,sha", [("../etc", "abc1234"), ("a/b/c", "abc1234"), ("bhautik7/demo", "abc/../x")]
)
async def test_bad_input_never_calls_github(repo, sha):
    seen: list[httpx.Request] = []
    async with mock_client({}, seen=seen) as client:
        with pytest.raises(ValueError):
            await fetch_commit_diff(client, repo, sha)
    assert seen == []


async def test_github_error_raises():
    async with mock_client({"message": "Not Found"}, status=404) as client:
        with pytest.raises(httpx.HTTPStatusError):
            await fetch_commit_diff(client, "bhautik7/demo", "abc1234")
