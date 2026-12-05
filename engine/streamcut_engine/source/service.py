"""Source stage orchestration: probe link -> project -> download/import pipeline.

Pipeline (one background task per project, progress 0..1):
  url:  download video (0..0.9, chat in parallel) -> probe -> audio WAV -> poster
  file: probe (sync, before the task) -> audio WAV (0..0.97) -> poster
Partial downloads stay in the project folder, so retry resumes.
"""

from __future__ import annotations

import asyncio
import logging
import time
from pathlib import Path

from ..config import AUDIO_BYTES_PER_SECOND, VIDEO_EXTENSIONS
from ..errors import EngineError
from ..media import ffmpeg
from ..media.tools import require_tool
from ..projects import ProjectStore
from ..schemas import (
    CreateFromFileRequest,
    CreateFromUrlRequest,
    LinkInfo,
    LinkKind,
    MediaInfo,
    Platform,
    Project,
    ProjectError,
    ProjectMetadata,
    ProjectSource,
    ProjectStatus,
    ProjectTaskResponse,
    SourceKind,
    TaskInfo,
)
from ..storage import ensure_free_space
from ..tasks import ProgressFn, TaskManager, ThreadProgress, run_in_thread
from . import chat, ytdlp
from .platforms import detect_platform, platform_of_host

log = logging.getLogger(__name__)

PROBE_CACHE_TTL_S = 30 * 60
DOWNLOAD_SHARE = 0.9
AUDIO_END = 0.97
AUDIO_FILE = "audio.wav"
CHAT_FILE = "chat.json"
POSTER_FILE = "cache/poster.jpg"


class SourceService:
    def __init__(self, store: ProjectStore, tasks: TaskManager) -> None:
        self.store = store
        self.tasks = tasks
        self._probe_cache: dict[str, tuple[float, LinkInfo]] = {}

    # --- link probe --------------------------------------------------------
    async def probe_link(self, url: str) -> LinkInfo:
        url = url.strip()
        cached = self._probe_cache.get(url)
        if cached and time.monotonic() - cached[0] < PROBE_CACHE_TTL_S:
            return cached[1]

        match = detect_platform(url)
        if match is None:
            if platform_of_host(url):
                raise EngineError("invalid_url", f"Not a video link: {url}", 400)
            raise EngineError("unsupported_platform", f"Unsupported link: {url}", 400)
        if match.kind == LinkKind.live:
            raise EngineError("live_not_supported", "Live streams are not supported, use the VOD link", 400)

        want_chat = match.platform == Platform.twitch and match.kind == LinkKind.vod
        info_coro = run_in_thread(lambda _: ytdlp.probe_url(url, match))
        chat_coro = run_in_thread(lambda _: chat.has_chat(match.video_id)) if want_chat else _false()
        info, has_chat = await asyncio.gather(info_coro, chat_coro)
        info.has_chat = has_chat
        self._probe_cache[url] = (time.monotonic(), info)
        return info

    # --- project creation --------------------------------------------------
    async def create_from_url(self, req: CreateFromUrlRequest) -> ProjectTaskResponse:
        require_tool("ffmpeg")
        link = await self.probe_link(req.url)
        quality = next((q for q in link.qualities if q.id == req.quality_id), None)
        if quality is None:
            raise EngineError("quality_unavailable", "Selected quality is not available", 400)
        size = ytdlp.estimate_size(quality, link.duration_s) or 0
        ensure_free_space(self.store.root, size + int((link.duration_s or 0) * AUDIO_BYTES_PER_SECOND))

        project = self.store.create(
            req.name or link.title,
            ProjectSource(
                kind=SourceKind.url,
                url=link.url,
                platform=link.platform,
                video_id=link.video_id,
                quality_id=quality.id,
                quality_label=quality.label,
            ),
            ProjectMetadata(
                title=link.title,
                channel=link.channel,
                duration_s=link.duration_s,
                thumbnail_url=link.thumbnail_url,
                height=quality.height,
                fps=quality.fps,
                size_bytes=quality.size_bytes,
                has_chat=link.has_chat,
            ),
        )
        project.auto_analyze = req.auto_analyze
        task = self._start(project)
        return ProjectTaskResponse(project=self.store.load(project.id), task=task)

    async def create_from_file(self, req: CreateFromFileRequest) -> ProjectTaskResponse:
        path = Path(req.path).expanduser()
        if path.suffix.lower() not in VIDEO_EXTENSIONS:
            raise EngineError(
                "unsupported_format",
                f"Unsupported file type {path.suffix or '(none)'}",
                400,
                params={"ext": path.suffix.lower()},
            )
        info: MediaInfo = await run_in_thread(lambda _: ffmpeg.probe(path))
        if not info.has_audio:
            raise EngineError("no_audio_stream", "The file has no audio track", 422)
        ensure_free_space(self.store.root, int(info.duration_s * AUDIO_BYTES_PER_SECOND))

        project = self.store.create(
            path.stem,
            ProjectSource(kind=SourceKind.file, file_path=str(path.resolve())),
            _metadata_from_media(ProjectMetadata(title=path.stem), info),
        )
        project.paths.video = str(path.resolve())  # imported in place, never copied
        project.auto_analyze = req.auto_analyze
        self.store.save(project, touch=False)
        task = self._start(project)
        return ProjectTaskResponse(project=self.store.load(project.id), task=task)

    async def retry(self, project_id: str) -> ProjectTaskResponse:
        project = self.store.load(project_id)
        if self.tasks.find_active(project_id):
            raise EngineError("task_running", "This project is already being processed", 409)
        if project.source.kind == SourceKind.url:
            require_tool("ffmpeg")
            folder = Path(project.dir)
            already = sum(p.stat().st_size for p in folder.glob("source*") if p.is_file())
            expected = project.metadata.size_bytes or ytdlp.estimate_size(None, project.metadata.duration_s)
            audio = int((project.metadata.duration_s or 0) * AUDIO_BYTES_PER_SECOND)
            ensure_free_space(folder, max((expected or 0) - already, 0) + audio)
        else:
            video = self.store.resolve(project, project.paths.video)
            if video is None or not video.is_file():
                raise EngineError("file_not_found", f"Source file is missing: {video}", 404, params={"path": str(video)})
        task = self._start(project)
        return ProjectTaskResponse(project=self.store.load(project.id), task=task)

    # --- pipeline ----------------------------------------------------------
    def _start(self, project: Project) -> TaskInfo:
        is_url = project.source.kind == SourceKind.url
        job = self._url_job(project.id) if is_url else self._file_job(project.id)
        task = self.tasks.submit("download" if is_url else "import", job, ref=project.id)
        project.task_id = task.id
        project.status = ProjectStatus.downloading if is_url else ProjectStatus.processing
        project.error = None
        self.store.save(project)
        return task

    def _url_job(self, project_id: str):
        async def job(progress: ProgressFn) -> None:
            p = self.store.load(project_id)
            folder = Path(p.dir)
            ffmpeg_path = require_tool("ffmpeg")
            tp = ThreadProgress(progress)
            chat_task: asyncio.Task[Path] | None = None
            if (
                p.source.platform == Platform.twitch
                and p.metadata.has_chat
                and p.source.video_id
                and not (folder / CHAT_FILE).is_file()
            ):
                vid, duration = p.source.video_id, p.metadata.duration_s
                chat_task = asyncio.create_task(
                    run_in_thread(lambda c: chat.download_chat(vid, folder / CHAT_FILE, duration, c))
                )
            elif (folder / CHAT_FILE).is_file():
                p.paths.chat = CHAT_FILE

            async def body() -> None:
                progress(0.0, stage="download")
                assert p.source.url and p.source.quality_id
                url, qid, expected = p.source.url, p.source.quality_id, p.metadata.size_bytes
                video = await run_in_thread(
                    lambda c: ytdlp.download(
                        url, qid, folder, ffmpeg_path, expected, c,
                        lambda f, t, stage: tp(f * DOWNLOAD_SHARE, stage=stage, transfer=t, force=stage != "download"),
                    )
                )
                p.paths.video = self.store.relativize(p, video)
                p.status = ProjectStatus.processing
                self.store.save(p)
                info = await run_in_thread(lambda _: ffmpeg.probe(video))
                _metadata_from_media(p.metadata, info)
                self.store.save(p)
                await self._process_media(p, video, info, progress, start=DOWNLOAD_SHARE)
                if chat_task is not None:
                    try:
                        await chat_task
                        p.paths.chat = CHAT_FILE
                    except Exception as exc:  # noqa: BLE001 - chat is optional
                        log.warning("chat download failed for %s: %s", p.id, exc)
                        p.metadata.has_chat = False

            await self._guard(p, body(), chat_task)

        return job

    def _file_job(self, project_id: str):
        async def job(progress: ProgressFn) -> None:
            p = self.store.load(project_id)

            async def body() -> None:
                video = self.store.resolve(p, p.paths.video)
                assert video is not None
                info = await run_in_thread(lambda _: ffmpeg.probe(video))
                await self._process_media(p, video, info, progress, start=0.0)

            await self._guard(p, body(), None)

        return job

    async def _guard(self, p: Project, body, chat_task: asyncio.Task | None) -> None:
        """Run the pipeline body and persist the final project status."""
        try:
            await body
        except asyncio.CancelledError:
            if chat_task:
                chat_task.cancel()
            p.status = ProjectStatus.cancelled
            p.task_id = None
            self.store.save(p)
            raise
        except EngineError as exc:
            if chat_task:
                chat_task.cancel()
            p.status = ProjectStatus.failed
            p.error = ProjectError(code=exc.code, message=exc.message)
            p.task_id = None
            self.store.save(p)
            raise
        except Exception as exc:
            if chat_task:
                chat_task.cancel()
            p.status = ProjectStatus.failed
            p.error = ProjectError(code="internal", message=str(exc) or exc.__class__.__name__)
            p.task_id = None
            self.store.save(p)
            raise
        else:
            p.status = ProjectStatus.ready
            p.error = None
            p.task_id = None
            self.store.save(p)

    async def _index_video(
        self, p: Project, video: Path, info: MediaInfo, progress: ProgressFn, tp: ThreadProgress, start: float
    ) -> Path:
        """Fragmented MP4 -> regular MP4 (stream copy). Our downloads are replaced in place; a user's
        imported file is never touched: the indexed copy goes into the project folder."""
        folder = Path(p.dir)
        inside = video.resolve().is_relative_to(folder.resolve())
        dst = folder / "source.mp4"
        ensure_free_space(folder, video.stat().st_size)
        span = (AUDIO_END - start) * 0.3
        progress(start, stage="index")
        tmp_dst = folder / "source.indexed.mp4"
        await run_in_thread(lambda c: ffmpeg.remux_indexed(video, tmp_dst, info.duration_s, c,
                                                           lambda f: tp(start + f * span, stage="index")))
        tmp_dst.replace(dst)
        if inside and video != dst:
            video.unlink(missing_ok=True)
        p.paths.video = self.store.relativize(p, dst)
        self.store.save(p)
        log.info("indexed fragmented MP4 for %s -> %s", p.id, dst.name)
        return dst

    async def _process_media(
        self, p: Project, video: Path, info: MediaInfo, progress: ProgressFn, start: float
    ) -> None:
        if not info.has_audio:
            raise EngineError("no_audio_stream", "The video has no audio track", 422)
        folder = Path(p.dir)
        tp = ThreadProgress(progress)
        if ffmpeg.is_fragmented_mp4(video):
            # one copy now instead of ~15 s on every later ffmpeg open (previews, export) of a long VOD
            video = await self._index_video(p, video, info, progress, tp, start)
            start = start + (AUDIO_END - start) * 0.3
        span = AUDIO_END - start
        progress(start, stage="audio")
        await run_in_thread(
            lambda c: ffmpeg.extract_audio(
                video, folder / AUDIO_FILE, info.duration_s, c, lambda f: tp(start + f * span, stage="audio")
            )
        )
        p.paths.audio = AUDIO_FILE
        self.store.save(p)

        progress(AUDIO_END, stage="poster")
        try:
            await run_in_thread(lambda c: ffmpeg.make_poster(video, folder / POSTER_FILE, info.duration_s, c))
            p.paths.poster = POSTER_FILE
        except EngineError as exc:  # a missing poster must not fail the import
            log.warning("poster failed for %s: %s", p.id, exc.message)
        self.store.save(p)


async def _false() -> bool:
    return False


def _metadata_from_media(meta: ProjectMetadata, info: MediaInfo) -> ProjectMetadata:
    meta.duration_s = info.duration_s
    meta.width = info.width
    meta.height = info.height
    meta.fps = info.fps
    meta.video_codec = info.video_codec
    meta.audio_codec = info.audio_codec
    meta.container = info.container
    meta.size_bytes = info.size_bytes
    return meta
