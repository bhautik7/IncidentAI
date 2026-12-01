import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI

from app import deployments, health, incidents, ingest
from app.auth import require_api_key
from app.config import Settings
from app.db import make_engine
from app.logs import configure_logging
from app.middleware import BodySizeLimitMiddleware, RequestIdMiddleware

log = logging.getLogger(__name__)


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or Settings()

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        configure_logging(settings.log_level)
        if settings.api_key is None and settings.allow_unauthenticated_dev:
            log.warning("ALLOW_UNAUTHENTICATED_DEV is on: /api/v1 has no auth. Local dev only.")
        elif settings.api_key is None:
            log.error("API_KEY is not set: every /api/v1 call gets 503.")
        yield
        await app.state.engine.dispose()

    app = FastAPI(title="IncidentIQ", lifespan=lifespan)
    app.state.settings = settings
    app.state.engine = make_engine(settings)
    # The last middleware added runs first. RequestId is outside, so a 413 has an ID too.
    app.add_middleware(BodySizeLimitMiddleware, max_bytes=settings.max_body_bytes)
    app.add_middleware(RequestIdMiddleware)
    app.include_router(health.router)  # probes stay public
    app.include_router(deployments.webhook_router)  # HMAC signature, not the API key
    protected = [Depends(require_api_key)]
    app.include_router(ingest.router, dependencies=protected)
    app.include_router(deployments.router, dependencies=protected)
    app.include_router(incidents.router, dependencies=protected)
    return app
