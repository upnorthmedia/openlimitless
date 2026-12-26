"""The API. Its shapes are described in docs/api/openapi.yaml."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI

import openlimitless.routes
from openlimitless import errors
from openlimitless.db import connect, open_pool
from openlimitless.discovery import modules
from openlimitless.migrate import migrate
from openlimitless.recordings.audio_storage import audio_storage


@asynccontextmanager
async def _database(app: FastAPI) -> AsyncIterator[None]:
    # A setting that is wrong stops the start, not the first request for audio.
    audio_storage()
    with connect() as conn:
        migrate(conn)
    with open_pool() as pool:
        app.state.pool = pool
        yield


def create_app() -> FastAPI:
    # FastAPI's own description is off, so openapi.yaml stays the only one.
    app = FastAPI(title="OpenLimitless", lifespan=_database, openapi_url=None, redirect_slashes=False)
    errors.install(app)
    for module in modules(openlimitless.routes).values():
        app.include_router(module.router)
    return app
