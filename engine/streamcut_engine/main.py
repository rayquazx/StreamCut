"""FastAPI application factory."""

from __future__ import annotations

from contextlib import asynccontextmanager
from typing import Any

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from pydantic.json_schema import models_json_schema

from . import __version__
from .api import router, ws_router
from .errors import EngineError, engine_error_handler
from .schemas import WS_MODELS
from .tasks import TaskManager

# Renderer origins: Vite dev server (http://localhost:*) and packaged app (file:// -> "null").
ALLOWED_ORIGINS = r"^(null|http://(localhost|127\.0\.0\.1)(:\d+)?)$"


def create_app(token: str | None = None) -> FastAPI:
    @asynccontextmanager
    async def lifespan(app: FastAPI):
        yield
        await app.state.tasks.shutdown()

    app = FastAPI(title="StreamCut Engine", version=__version__, lifespan=lifespan)
    app.state.token = token
    app.state.tasks = TaskManager()

    app.add_middleware(
        CORSMiddleware,
        allow_origin_regex=ALLOWED_ORIGINS,
        allow_methods=["*"],
        allow_headers=["*"],
    )
    app.add_exception_handler(EngineError, engine_error_handler)
    app.include_router(router)
    app.include_router(ws_router)

    def openapi() -> dict[str, Any]:
        if app.openapi_schema:
            return app.openapi_schema
        schema = FastAPI.openapi(app)
        # WebSocket messages are not routes, so add their models explicitly.
        _, defs = models_json_schema(
            [(m, "serialization") for m in WS_MODELS],
            ref_template="#/components/schemas/{model}",
        )
        schema.setdefault("components", {}).setdefault("schemas", {}).update(defs.get("$defs", {}))
        app.openapi_schema = schema
        return schema

    app.openapi = openapi  # type: ignore[method-assign]
    return app
