"""Health endpoints.

/livez: the process is alive. It does not touch the database.
/readyz: the database answers and its schema is at the Alembic head revision.
"""

import asyncio
import logging
from functools import lru_cache
from pathlib import Path

from alembic.runtime.migration import MigrationContext
from alembic.script import ScriptDirectory
from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

logger = logging.getLogger(__name__)
router = APIRouter()

ALEMBIC_DIR = Path(__file__).resolve().parent.parent / "alembic"


@lru_cache(maxsize=1)
def expected_head() -> str | None:
    """The head revision in the migration scripts. None if there are no scripts."""
    return ScriptDirectory(str(ALEMBIC_DIR)).get_current_head()


@router.get("/livez")
async def livez() -> dict[str, str]:
    return {"status": "ok"}


async def _run_checks(engine: AsyncEngine, checks: dict[str, str]) -> None:
    async with engine.connect() as conn:
        await conn.execute(text("SELECT 1"))
        checks["database"] = "ok"
        current = await conn.run_sync(
            lambda sync_conn: MigrationContext.configure(sync_conn).get_current_revision()
        )
    if current == expected_head():
        checks["migrations"] = "ok"
    else:
        checks["migrations"] = "error"
        logger.warning(
            "database revision is not head",
            extra={"current_revision": current, "head_revision": expected_head()},
        )


@router.get("/readyz")
async def readyz(request: Request) -> JSONResponse:
    checks = {"database": "error", "migrations": "skipped"}
    try:
        async with asyncio.timeout(request.app.state.settings.readyz_timeout_seconds):
            await _run_checks(request.app.state.engine, checks)
    except Exception as exc:
        # Probes run often. Log one short line, not a full traceback each time.
        logger.warning("readiness check failed", extra={"error": type(exc).__name__})

    ready = all(value == "ok" for value in checks.values())
    return JSONResponse(
        status_code=200 if ready else 503,
        content={"status": "ok" if ready else "error", "checks": checks},
    )
