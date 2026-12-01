import json
import uuid

import pytest
from pydantic import SecretStr
from sqlalchemy import select
from sqlalchemy.ext.asyncio import create_async_engine

from app.auth import github_signature, verify_github_signature
from app.config import Settings
from app.models import Deployment

KEY = SecretStr("test-key-123")
HOOK_SECRET = "hook-secret"
HOOK = "/api/v1/webhooks/github"


@pytest.mark.parametrize("headers", [{}, {"X-Api-Key": "wrong"}])
async def test_api_needs_the_key(make_client, headers):
    async with make_client(api_key=KEY) as client:
        r = await client.get("/api/v1/incidents", headers=headers)
    assert r.status_code == 401


async def test_right_key_passes(make_client):
    async with make_client(api_key=KEY) as client:
        r = await client.get("/api/v1/incidents", headers={"X-Api-Key": "test-key-123"})
    assert r.status_code == 200


async def test_no_key_fails_closed(make_client):
    async with make_client(allow_unauthenticated_dev=False) as client:
        r = await client.get("/api/v1/incidents")
    assert r.status_code == 503


@pytest.mark.parametrize("empty", ["", "   "])
def test_empty_secrets_mean_not_set(empty):
    s = Settings(_env_file=None, api_key=empty, github_webhook_secret=empty, llm_api_key=empty)
    assert s.api_key is None
    assert s.github_webhook_secret is None
    assert s.llm_api_key is None


async def test_empty_api_key_does_not_open_the_api(make_client):
    async with make_client(api_key="", allow_unauthenticated_dev=False) as client:
        r = await client.get("/api/v1/incidents", headers={"X-Api-Key": ""})
    assert r.status_code == 503


async def test_probes_stay_public(make_client):
    async with make_client(api_key=KEY) as client:
        r = await client.get("/livez")
    assert r.status_code == 200


def test_signature_check():
    body = b'{"a": 1}'
    good = github_signature(HOOK_SECRET, body)
    assert verify_github_signature(HOOK_SECRET, body, good)
    assert not verify_github_signature(HOOK_SECRET, body + b" ", good)  # body changed
    assert not verify_github_signature("other", body, good)
    assert not verify_github_signature(HOOK_SECRET, body, None)
    assert not verify_github_signature(HOOK_SECRET, body, good.removeprefix("sha256="))
    assert not verify_github_signature("", body, github_signature("", body))  # empty key


def deploy_event(repo: str, state: str = "success") -> bytes:
    return json.dumps(
        {
            "deployment_status": {"state": state},
            "deployment": {
                "sha": "abc1234def",
                "environment": "prod",
                "ref": "v1.2.3",
                "payload": {"service": "payments"},
            },
            "repository": {"full_name": repo},
        }
    ).encode()


def signed(body: bytes, event: str) -> dict[str, str]:
    return {
        "X-Hub-Signature-256": github_signature(HOOK_SECRET, body),
        "X-GitHub-Event": event,
        "Content-Type": "application/json",
    }


async def test_webhook_records_successful_deploy(make_client, db_url):
    repo = f"bhautik7/r-{uuid.uuid4().hex[:8]}"
    body = deploy_event(repo)
    # The API key is on, but the webhook does not need it: the signature is enough.
    async with make_client(api_key=KEY, github_webhook_secret=SecretStr(HOOK_SECRET)) as client:
        r = await client.post(HOOK, content=body, headers=signed(body, "deployment_status"))
    assert r.status_code == 202
    assert r.json()["status"] == "recorded"

    engine = create_async_engine(db_url)
    async with engine.connect() as conn:
        row = (
            await conn.execute(
                select(Deployment.service, Deployment.version).where(
                    Deployment.repo_full_name == repo
                )
            )
        ).one()
    await engine.dispose()
    assert tuple(row) == ("payments", "v1.2.3")


async def test_webhook_rejects_bad_signature(make_client):
    body = deploy_event("bhautik7/x")
    headers = signed(body, "deployment_status") | {"X-Hub-Signature-256": "sha256=00"}
    async with make_client(github_webhook_secret=SecretStr(HOOK_SECRET)) as client:
        r = await client.post(HOOK, content=body, headers=headers)
    assert r.status_code == 401


async def test_webhook_off_without_secret(make_client):
    body = deploy_event("bhautik7/x")
    async with make_client() as client:
        r = await client.post(HOOK, content=body, headers=signed(body, "deployment_status"))
    assert r.status_code == 503


@pytest.mark.parametrize(
    "event, body, status, result",
    [
        ("ping", b'{"zen": "x"}', 200, "pong"),
        ("push", b"{}", 202, "ignored"),
        ("deployment_status", deploy_event("bhautik7/x", state="failure"), 202, "ignored"),
    ],
)
async def test_webhook_ignores_other_events(make_client, event, body, status, result):
    async with make_client(github_webhook_secret=SecretStr(HOOK_SECRET)) as client:
        r = await client.post(HOOK, content=body, headers=signed(body, event))
    assert r.status_code == status
    assert r.json()["status"] == result


@pytest.mark.parametrize(
    "payload",
    [
        {"deployment_status": "success"},
        {"deployment_status": {"state": "success"}, "deployment": [], "repository": "x"},
        {
            "deployment_status": {"state": "success"},
            "deployment": {"sha": "abc1234", "environment": "prod"},
            "repository": {"full_name": 123},
        },
    ],
)
async def test_webhook_odd_types_never_give_500(make_client, payload):
    body = json.dumps(payload).encode()
    async with make_client(github_webhook_secret=SecretStr(HOOK_SECRET)) as client:
        r = await client.post(HOOK, content=body, headers=signed(body, "deployment_status"))
    assert r.status_code in {202, 422}


async def test_webhook_bad_payload_gives_422(make_client):
    body = deploy_event("not a repo name")
    async with make_client(github_webhook_secret=SecretStr(HOOK_SECRET)) as client:
        r = await client.post(HOOK, content=body, headers=signed(body, "deployment_status"))
    assert r.status_code == 422
