from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI

from app import deployments, health, incidents, ingest
from app.config import Settings
from app.db import make_engine
from app.logs import configure_logging
from app.middleware import RequestIdMiddleware


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or Settings()

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        configure_logging(settings.log_level)
        yield
        await app.state.engine.dispose()

    app = FastAPI(title="IncidentIQ", lifespan=lifespan)
    app.state.settings = settings
    app.state.engine = make_engine(settings)
    app.add_middleware(RequestIdMiddleware)
    app.include_router(health.router)
    app.include_router(ingest.router)
    app.include_router(deployments.router)
    app.include_router(incidents.router)
    return app
