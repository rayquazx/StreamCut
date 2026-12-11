"""FastAPI application factory."""

from __future__ import annotations

import os

import asyncio
import logging
from contextlib import asynccontextmanager
from pathlib import Path
from collections.abc import Callable
from typing import Any

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from pydantic.json_schema import models_json_schema

from . import __version__
from .detect.moments import MomentService
from .composition.faces import FaceDetector
from .composition.service import CompositionService, default_detector
from .editor.service import EditorService
from .export.service import ExportService
from .analysis.pipeline import AnalysisEngines, AnalysisService, default_engines
from .api import router, ws_router
from .config import default_projects_dir
from .errors import EngineError, engine_error_handler
from .schemas import WS_MODELS, ProjectStatus, TaskInfo, TaskStatus
from .profiles import ProfileStore
from .projects import ProjectStore
from .source.sections import SectionService
from .source.service import SourceService
from .batch.service import BatchService
from .events import EventBus
from .watch.service import Watcher
from .library.index import LibraryIndex
from .posts.service import PostsService
from .templates.service import TemplateService
from .compilation.service import CompilationService
from .resources.metrics import Monitor
from .settings import SettingsStore
from .llm import LlmKeys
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
            # the app was closed during a download/import: continue it (yt-dlp keeps the partial files)
            for pid in app.state.projects.interrupted_sources:
                try:
                    await app.state.source.retry(pid)
                    log.info("resumed interrupted download/import of %s", pid)
                except Exception as exc:  # noqa: BLE001 - e.g. file gone, disk full: stays interrupted, retry by hand
                    log.warning("cannot resume download/import of %s: %s", pid, exc)
            # the app was closed during an analysis: continue it from the saved chunks
            for pid in app.state.projects.interrupted_analyses:
                try:
                    app.state.analysis.start(pid)
                    log.info("resumed interrupted analysis of %s", pid)
                except Exception as exc:  # noqa: BLE001 - a broken project must not stop the engine
                    log.warning("cannot resume analysis of %s: %s", pid, exc)
            app.state.source.resume_previews()  # fast mode: a preview cut off by closing the app
        except OSError as exc:
            log.warning("cannot scan projects dir: %s", exc)
        app.state.ytdlp_latest = None
        if app.state.settings.current.check_updates:
            async def check() -> None:
                from .tasks import run_in_thread
                from .tools_service import latest_ytdlp

                app.state.ytdlp_latest = await run_in_thread(lambda _: latest_ytdlp())

            app.state.update_check = asyncio.create_task(check())
        app.state.monitor.start()
        app.state.watcher.start()
        yield
        await app.state.watcher.stop()
        app.state.monitor.stop()
        await app.state.tasks.shutdown()

    app = FastAPI(title="StreamCut Engine", version=__version__, lifespan=lifespan)
    app.state.token = token
    app.state.settings = SettingsStore()
    app.state.llm_keys = LlmKeys()
    def lane_limit(lane: str) -> int | None:  # the job queue reads Settings on the fly
        s = app.state.settings.current
        return {"network": s.max_parallel_downloads, "heavy": s.max_parallel_analyses, "export": 1}.get(lane)

    app.state.tasks = TaskManager(lane_limit)
    app.state.settings.on_change(lambda _s: app.state.tasks.redispatch())
    app.state.monitor = Monitor(
        lambda: [Path(app.state.projects.root), app.state.settings.export_dir()],
        lambda: [t.kind for t in app.state.tasks.list() if t.status == 'running'],
    )
    # explicit projects_dir (tests, STREAMCUT_PROJECTS_DIR) wins over the folder chosen in Settings
    app.state.projects = ProjectStore(projects_dir or app.state.settings.projects_dir())
    if projects_dir is None:
        app.state.settings.on_change(lambda s: setattr(app.state.projects, 'root', app.state.settings.projects_dir()))
    app.state.source = SourceService(app.state.projects, app.state.tasks)
    app.state.batch = BatchService(app.state.projects, app.state.source)
    app.state.events = EventBus()
    app.state.watcher = Watcher(app.state.batch, lambda: app.state.settings.current, app.state.events)
    app.state.moments = MomentService(app.state.projects)
    app.state.library = LibraryIndex(app.state.projects, app.state.moments)
    app.state.composition = CompositionService(app.state.projects, app.state.moments, face_detector)
    app.state.sections = app.state.composition.sections = SectionService(app.state.projects, app.state.tasks)
    app.state.editor = EditorService(app.state.projects, app.state.moments, app.state.composition, app.state.tasks)
    app.state.export = ExportService(app.state.projects, app.state.moments, app.state.composition, app.state.editor,
                                     app.state.tasks, app.state.settings)
    app.state.analysis = AnalysisService(app.state.projects, app.state.tasks, app.state.moments, analysis_engines)
    app.state.analysis.speech_language = lambda: app.state.settings.current.speech_language
    app.state.analysis.ai_device = lambda: app.state.settings.current.ai_device

    def classifier():  # blocking probe; STREAMCUT_LLM=off (tests) keeps the rules
        if os.environ.get("STREAMCUT_LLM") == "off":
            return None
        from . import llm

        return llm.resolve(app.state.settings.current, app.state.llm_keys)[0]

    app.state.analysis.classifier = classifier
    app.state.posts = PostsService(app.state.projects, app.state.moments, app.state.editor, classifier)
    app.state.export.posts = app.state.posts
    app.state.templates = TemplateService(app.state.projects, app.state.moments, app.state.composition)
    app.state.compilations = CompilationService(app.state.projects, app.state.moments, app.state.composition,
                                                app.state.editor, app.state.export, app.state.library,
                                                app.state.tasks, app.state.settings)
    profiles = app.state.profiles = ProfileStore()
    app.state.moments.on_feedback = profiles.record_feedback
    app.state.analysis.examples = profiles.examples
    app.state.analysis.profile_emotes = profiles.custom_emotes
    app.state.analysis.on_analyzed = lambda p, columns: profiles.record_baseline(p, columns, p.id)
    app.state.tasks.on_finished(lambda info: _chain_analysis(app, info))
    app.state.tasks.on_finished(lambda info: _channel_template(app, info))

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


def _channel_template(app: FastAPI, info: TaskInfo) -> None:
    """Analysis done for a project of a watched channel with a default look -> apply it to the batch."""
    if info.kind != "analysis" or info.status != TaskStatus.done or not info.ref:
        return
    try:
        p = app.state.projects.load(info.ref)
        platform = p.source.platform.value if p.source.platform else None
        tid = app.state.watcher.template_for(platform, p.metadata.channel)
        if tid:
            from .schemas import TemplateApply

            app.state.templates.apply(p.id, tid, TemplateApply(scope="selected"))
            log.info("applied the channel template %s to %s", tid, p.id)
    except Exception as exc:  # noqa: BLE001 - the analysis succeeded; the look can be applied by hand
        log.warning("channel template for %s not applied: %s", info.ref, exc)


def _chain_analysis(app: FastAPI, info: TaskInfo) -> None:
    """Source ready + project.auto_analyze -> queue its analysis (several VODs process unattended)."""
    if info.kind not in ("download", "import") or info.status != TaskStatus.done or not info.ref:
        return
    try:
        project = app.state.projects.load(info.ref)
        if project.auto_analyze and project.status == ProjectStatus.ready:
            app.state.analysis.start(project.id)
            log.info("queued analysis of %s after its source was ready", project.id)
    except Exception as exc:  # noqa: BLE001 - the download itself succeeded; the user can start the analysis by hand
        log.warning("cannot queue the analysis of %s: %s", info.ref, exc)
