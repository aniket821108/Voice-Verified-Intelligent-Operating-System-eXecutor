"""FastAPI application factory for the VYRONIX Core Backend."""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI

from vyronix import __app_name__, __version__
from vyronix.api.routes import router
from vyronix.core.container import ApplicationContainer, build_container
from vyronix.voice.service import VoiceSession


def create_app(container: ApplicationContainer | None = None) -> FastAPI:
    """Create and configure the FastAPI core backend instance."""
    app_container = container or build_container()

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        await app_container.startup()
        try:
            yield
        finally:
            app.state.voice.cancel()
            if app.state.voice.busy:
                await app.state.voice.task
            await app_container.shutdown()

    app = FastAPI(
        title=f"{__app_name__} Core API",
        version=__version__,
        docs_url="/api/docs",
        redoc_url=None,
        lifespan=lifespan,
    )
    app.state.container = app_container
    app.state.voice = VoiceSession(app_container)
    app.include_router(router)
    return app
