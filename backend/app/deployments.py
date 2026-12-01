import json
import logging
from typing import Any

from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import BaseModel, Field, ValidationError
from sqlalchemy import literal_column
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncConnection

from app.auth import SIGNATURE_HEADER, verify_github_signature
from app.models import Deployment

log = logging.getLogger(__name__)

router = APIRouter(prefix="/api/v1")
# No API key on this router: GitHub cannot send one. The HMAC signature protects it.
webhook_router = APIRouter(prefix="/api/v1/webhooks")


class DeploymentIn(BaseModel):
    service: str = Field(min_length=1, max_length=100)
    environment: str = Field(min_length=1, max_length=50)
    commit_sha: str = Field(pattern=r"^[0-9a-fA-F]{7,40}$")
    repo_full_name: str = Field(max_length=200, pattern=r"^[\w.-]+/[\w.-]+$")
    version: str | None = Field(default=None, max_length=100)


class DeploymentOut(BaseModel):
    id: int
    created: bool


async def upsert_deployment(conn: AsyncConnection, body: DeploymentIn) -> DeploymentOut:
    stmt = (
        insert(Deployment)
        .values(
            service=body.service,
            environment=body.environment,
            commit_sha=body.commit_sha.lower(),
            repo_full_name=body.repo_full_name,
            version=body.version,
        )
        # A CI retry sends the same deploy again. Keep the first row and its deployed_at.
        .on_conflict_do_update(
            index_elements=["repo_full_name", "environment", "commit_sha"],
            set_={"version": insert(Deployment).excluded.version},
        )
        # xmax = 0 is true only for a new row. It tells insert from update in one query.
        .returning(Deployment.id, literal_column("(xmax = 0)").label("created"))
    )
    row = (await conn.execute(stmt)).one()
    return DeploymentOut(id=row.id, created=row.created)


@router.post("/deployments", status_code=201)
async def record_deployment(
    body: DeploymentIn, request: Request, response: Response
) -> DeploymentOut:
    async with request.app.state.engine.begin() as conn:
        out = await upsert_deployment(conn, body)
    if not out.created:
        response.status_code = 200
    return out


def _obj(value: Any) -> dict[str, Any]:
    """A signed payload can still have odd types. A non-object counts as empty."""
    return value if isinstance(value, dict) else {}


def deployment_from_github(payload: dict[str, Any]) -> DeploymentIn | None:
    """Map a successful deployment_status event to a deploy. Other states give None.

    The service name comes from deployment.payload.service. If it is not set,
    we use the repository name (the part after the slash).
    """
    if _obj(payload.get("deployment_status")).get("state") != "success":
        return None
    deploy = _obj(payload.get("deployment"))
    repo = _obj(payload.get("repository")).get("full_name")
    repo = repo if isinstance(repo, str) else ""
    extra = deploy.get("payload")
    if isinstance(extra, str):  # GitHub can send the payload as a JSON string
        try:
            extra = json.loads(extra)
        except ValueError:
            extra = None
    service = extra.get("service") if isinstance(extra, dict) else None
    return DeploymentIn(
        service=service or repo.rpartition("/")[2],
        environment=deploy.get("environment") or "",
        commit_sha=deploy.get("sha") or "",
        repo_full_name=repo,
        version=deploy.get("ref"),
    )


@webhook_router.post("/github", status_code=202)
async def github_webhook(request: Request, response: Response) -> dict:
    secret = request.app.state.settings.github_webhook_secret
    if secret is None:
        raise HTTPException(status_code=503, detail="GitHub webhook is not configured")

    # Check the signature on the raw bytes, before we parse anything.
    body = await request.body()
    if not verify_github_signature(
        secret.get_secret_value(), body, request.headers.get(SIGNATURE_HEADER)
    ):
        raise HTTPException(status_code=401, detail="bad signature")

    event = request.headers.get("X-GitHub-Event", "")
    if event == "ping":
        response.status_code = 200
        return {"status": "pong"}
    if event != "deployment_status":
        return {"status": "ignored", "event": event}

    try:
        payload = json.loads(body)
        deploy = deployment_from_github(payload) if isinstance(payload, dict) else None
    except (ValueError, ValidationError) as exc:  # ValidationError: bad sha, repo or names
        log.warning("bad GitHub deployment_status payload: %s", type(exc).__name__)
        raise HTTPException(status_code=422, detail="bad deployment_status payload") from None
    if deploy is None:
        return {"status": "ignored", "event": event}

    async with request.app.state.engine.begin() as conn:
        out = await upsert_deployment(conn, deploy)
    return {"status": "recorded", "deployment_id": out.id, "created": out.created}
