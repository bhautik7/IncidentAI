"""Health endpoints.

/livez: the process is alive. It does not touch the database.
/readyz: the database answers and its schema is at the Alembic head revision.
"""

import logging
from functools import lru_cache
from pathlib import Path

from alembic.runtime.migration import MigrationContext
from alembic.script import ScriptDirectory
from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse
from sqlalchemy import text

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


@router.get("/readyz")
async def readyz(request: Request) -> JSONResponse:
    checks = {"database": "error", "migrations": "skipped"}
    try:
        async with request.app.state.engine.connect() as conn:
            await conn.execute(text("SELECT 1"))
            checks["database"] = "ok"
            current = await conn.run_sync(
                lambda sync_conn: MigrationContext.configure(sync_conn).get_current_revision()
            )
        checks["migrations"] = "ok" if current == expected_head() else "error"
        if checks["migrations"] == "error":
            logger.warning(
                "database revision is not head",
                extra={"current_revision": current, "head_revision": expected_head()},
            )
    except Exception:
        logger.warning("readiness check failed", exc_info=True)

    ready = all(value == "ok" for value in checks.values())
    return JSONResponse(
        status_code=200 if ready else 503,
        content={"status": "ok" if ready else "error", "checks": checks},
    )
