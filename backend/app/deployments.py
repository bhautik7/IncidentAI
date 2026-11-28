from fastapi import APIRouter, Request, Response
from pydantic import BaseModel, Field
from sqlalchemy import literal_column
from sqlalchemy.dialects.postgresql import insert

from app.models import Deployment

router = APIRouter(prefix="/api/v1")


class DeploymentIn(BaseModel):
    service: str = Field(min_length=1, max_length=100)
    environment: str = Field(min_length=1, max_length=50)
    commit_sha: str = Field(pattern=r"^[0-9a-fA-F]{7,40}$")
    repo_full_name: str = Field(max_length=200, pattern=r"^[\w.-]+/[\w.-]+$")
    version: str | None = Field(default=None, max_length=100)


class DeploymentOut(BaseModel):
    id: int
    created: bool


@router.post("/deployments", status_code=201)
async def record_deployment(
    body: DeploymentIn, request: Request, response: Response
) -> DeploymentOut:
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
    async with request.app.state.engine.begin() as conn:
        row = (await conn.execute(stmt)).one()

    if not row.created:
        response.status_code = 200
    return DeploymentOut(id=row.id, created=row.created)
