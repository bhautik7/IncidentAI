import re
from pathlib import PurePosixPath
from typing import Any

import httpx

from app.file_selector import Chooser

MAX_FILES = 20
MAX_LINES = 300
MAX_LINES_PER_FILE = 60

REPO_RE = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")
SHA_RE = re.compile(r"^[0-9a-fA-F]{7,40}$")

# Generated files: large, and they never explain a bug.
LOCKFILES = frozenset(
    {
        "package-lock.json",
        "yarn.lock",
        "pnpm-lock.yaml",
        "poetry.lock",
        "uv.lock",
        "Pipfile.lock",
        "Cargo.lock",
        "go.sum",
        "composer.lock",
        "Gemfile.lock",
    }
)


def _check_input(repo_full_name: str, commit_sha: str) -> None:
    """Stop bad values before they go into the URL path."""
    if not REPO_RE.fullmatch(repo_full_name) or any(
        part in {".", ".."} for part in repo_full_name.split("/")
    ):
        raise ValueError("bad repo name")
    if not SHA_RE.fullmatch(commit_sha):
        raise ValueError("bad commit sha")


def _is_lockfile(path: str) -> bool:
    return PurePosixPath(path).name in LOCKFILES


def _fits(files: list[dict[str, Any]], max_files: int, max_lines: int, per_file: int) -> bool:
    """True if the caps cut nothing. Then pass 1 is not needed."""
    if len(files) > max_files:
        return False
    total = 0
    for f in files:
        n = len((f.get("patch") or "").splitlines())
        if n > per_file:
            return False
        total += n
    return total <= max_lines


async def fetch_commit_diff(
    client: httpx.AsyncClient,
    repo_full_name: str,
    commit_sha: str,
    token: str | None = None,
    *,
    max_files: int = MAX_FILES,
    max_lines: int = MAX_LINES,
    max_lines_per_file: int = MAX_LINES_PER_FILE,
    choose: Chooser | None = None,
) -> dict[str, Any]:
    """Get one commit diff from the GitHub API, capped by max_files and max_lines."""
    _check_input(repo_full_name, commit_sha)

    headers = {"Accept": "application/vnd.github+json", "X-GitHub-Api-Version": "2022-11-28"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    response = await client.get(f"/repos/{repo_full_name}/commits/{commit_sha}", headers=headers)
    response.raise_for_status()  # 404, 403 rate limit, 5xx: the provider is skipped
    payload = response.json()
    all_files = payload.get("files") or []

    candidates = [f for f in all_files if not _is_lockfile(f.get("filename", ""))]
    selected_by = "order"
    if choose is not None and not _fits(candidates, max_files, max_lines, max_lines_per_file):
        summaries = [
            {
                "filename": f.get("filename", ""),
                "additions": f.get("additions", 0),
                "deletions": f.get("deletions", 0),
            }
            for f in candidates
        ]
        try:
            chosen = await choose(summaries)
        except Exception:
            chosen = []
        known = {f.get("filename") for f in all_files}
        first = [n for n in dict.fromkeys(chosen) if n in known]  # no invented names
        if first:
            rank = {n: i for i, n in enumerate(first)}
            # sorted() is stable: the other files keep the GitHub order.
            all_files = sorted(all_files, key=lambda f: rank.get(f.get("filename"), len(rank)))
            selected_by = "llm"

    files: list[dict[str, Any]] = []
    skipped_lockfiles: list[str] = []
    omitted: list[dict[str, Any]] = []
    lines_used = 0
    truncated = False
    for f in all_files:
        name = f.get("filename", "")
        if _is_lockfile(name):
            skipped_lockfiles.append(name)
            continue
        room = max_lines - lines_used
        if len(files) >= max_files or room <= 0:
            truncated = True
            omitted.append(
                {
                    "filename": name,
                    "additions": f.get("additions", 0),
                    "deletions": f.get("deletions", 0),
                }
            )
            continue
        # GitHub leaves out "patch" for very large or binary files.
        all_lines = (f.get("patch") or "").splitlines()
        patch_lines = all_lines[:max_lines_per_file]
        if len(patch_lines) < len(all_lines):
            truncated = True
        if len(patch_lines) > room:
            patch_lines = patch_lines[:room]
            truncated = True
        files.append(
            {
                "filename": name,
                "status": f.get("status"),
                "additions": f.get("additions", 0),
                "deletions": f.get("deletions", 0),
                "patch": "\n".join(patch_lines),
            }
        )
        lines_used += len(patch_lines)

    return {
        "commit_sha": payload.get("sha", commit_sha),
        "files": files,
        "truncated": truncated,
        "total_files": len(all_files),
        "skipped_lockfiles": skipped_lockfiles,
        "omitted_files": omitted,
        "selected_by": selected_by,
    }
