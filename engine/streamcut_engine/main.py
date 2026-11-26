"""FastAPI application factory."""

from __future__ import annotations

import logging
from contextlib import asynccontextmanager
from pathlib import Path
from collections.abc import Callable
from typing import Any

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from pydantic.json_schema import models_json_schema

from . import __version__
from .analysis.moments import MomentService
from .composition.faces import FaceDetector
from .composition.service import CompositionService, default_detector
from .editor.service import EditorService
from .analysis.pipeline import AnalysisEngines, AnalysisService, default_engines
from .api import router, ws_router
from .config import default_projects_dir
from .errors import EngineError, engine_error_handler
from .schemas import WS_MODELS
from .projects import ProjectStore
from .source.service import SourceService
from .tasks import TaskManager

log = logging.getLogger(__name__)

# Renderer origins: Vite dev server (http://localhost:*) and packaged app (file:// -> "null").
ALLOWED_ORIGINS = r"^(null|http://(localhost|127\.0\.0\.1)(:\d+)?)$"


def create_app(
    token: str | None = None,
    projects_dir: Path | None = None,
    analysis_engines: Callable[[], AnalysisEngines] = default_engines,
    face_detector: Callable[[], FaceDetector] = default_detector,
) -> FastAPI:
    @asynccontextmanager
    async def lifespan(app: FastAPI):
        try:
            stale = app.state.projects.mark_interrupted()
            if stale:
                log.info("marked %d interrupted project(s)", stale)
        except OSError as exc:
            log.warning("cannot scan projects dir: %s", exc)
        yield
        await app.state.tasks.shutdown()

    app = FastAPI(title="StreamCut Engine", version=__version__, lifespan=lifespan)
    app.state.token = token
    app.state.tasks = TaskManager()
    app.state.projects = ProjectStore(projects_dir or default_projects_dir())
    app.state.source = SourceService(app.state.projects, app.state.tasks)
    app.state.moments = MomentService(app.state.projects)
    app.state.composition = CompositionService(app.state.projects, app.state.moments, face_detector)
    app.state.editor = EditorService(app.state.projects, app.state.moments, app.state.composition, app.state.tasks)
    app.state.analysis = AnalysisService(app.state.projects, app.state.tasks, app.state.moments, analysis_engines)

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
