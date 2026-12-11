"""Source stage orchestration: probe link -> project -> download/import pipeline.

Pipeline (one background task per project, progress 0..1):
  url:  download video (0..0.9, chat in parallel) -> probe -> audio WAV -> poster -> rest of the chat (0.97..1)
  url, fast mode: download audio only (0..0.8, chat in parallel) -> audio WAV -> rest of the chat (0.97..1)
        -> ready (the analysis may start);
        then a separate background task fetches the <=360p preview and the poster, and the clips' pieces
        come later on demand (sections.py)
  file: probe (sync, before the task) -> audio WAV (0..0.97) -> poster
Partial downloads stay in the project folder, so retry resumes.
"""

from __future__ import annotations

import asyncio
import logging
import time
from dataclasses import dataclass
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
from .sections import SECTIONS_DIR, video_ref

log = logging.getLogger(__name__)

PROBE_CACHE_TTL_S = 30 * 60
DOWNLOAD_SHARE = 0.9
FAST_DOWNLOAD_SHARE = 0.8
AUDIO_END = 0.97
AUDIO_FILE = "audio.wav"
CHAT_FILE = "chat.json"
POSTER_FILE = "cache/poster.jpg"
PREVIEW_TASK = "preview_video"
FULL_VIDEO_TASK = "full_video"
PREVIEW_BYTES_PER_SECOND = 60_000  # ~0.5 Mbit/s for 360p with sound: a disk check, not a promise
# the platform offers no separate audio: fall back to the full download
NO_AUDIO_ONLY = ("quality_unavailable", "no_formats")


@dataclass
class ChatJob:
    """Chat replay downloading next to the media; the worker thread updates frac/messages."""

    task: asyncio.Task[Path]
    frac: float = 0.0
    messages: int = 0

    def update(self, frac: float, messages: int) -> None:
        self.frac, self.messages = frac, messages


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
        if match.kind == LinkKind.channel:
            # not an error for the UI: it offers the channel's latest VODs instead (POST /channels/vods)
            raise EngineError("channel_link", "This is a channel link, not a VOD", 400,
                              params={"platform": match.platform.value, "channel": match.video_id})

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
        duration = link.duration_s or 0
        if req.fast_mode:  # compressed audio + WAV + preview; the pieces are checked when fetched
            size = int(duration * PREVIEW_BYTES_PER_SECOND)
        else:
            size = ytdlp.estimate_size(quality, link.duration_s) or 0
        ensure_free_space(self.store.root, size + int(duration * AUDIO_BYTES_PER_SECOND))

        project = self.store.create(
            req.name or link.title,
            ProjectSource(
                kind=SourceKind.url,
                url=link.url,
                platform=link.platform,
                video_id=link.video_id,
                quality_id=quality.id,
                quality_label=quality.label,
                fast_mode=req.fast_mode,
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
                published_at=link.published_at,
                category=link.category,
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
            _metadata_from_media(ProjectMetadata(title=path.stem, published_at=path.stat().st_mtime), info),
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
            audio = int((project.metadata.duration_s or 0) * AUDIO_BYTES_PER_SECOND)
            if project.source.fast_mode:
                ensure_free_space(folder, audio + int((project.metadata.duration_s or 0) * PREVIEW_BYTES_PER_SECOND))
            else:
                already = sum(p.stat().st_size for p in folder.glob("source*") if p.is_file())
                expected = project.metadata.size_bytes or ytdlp.estimate_size(None, project.metadata.duration_s)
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
        if not is_url:
            job = self._file_job(project.id)
        elif project.source.fast_mode:
            job = self._fast_job(project.id)
        else:
            job = self._url_job(project.id)
        task = self.tasks.submit("download" if is_url else "import", job, ref=project.id)
        project.task_id = task.id
        project.status = ProjectStatus.downloading if is_url else ProjectStatus.processing
        project.error = None
        self.store.save(project)
        return task

    def _start_chat(self, p: Project) -> ChatJob | None:
        folder = Path(p.dir)
        if (folder / CHAT_FILE).is_file():
            p.paths.chat = CHAT_FILE
            return None
        if p.source.platform == Platform.twitch and p.metadata.has_chat and p.source.video_id:
            vid, duration = p.source.video_id, p.metadata.duration_s
            job: ChatJob

            def run(cancel) -> Path:
                return chat.download_chat(vid, folder / CHAT_FILE, duration, cancel, job.update)

            job = ChatJob(asyncio.create_task(run_in_thread(run)))
            return job
        return None

    @staticmethod
    async def _finish_chat(p: Project, job: ChatJob | None, progress: ProgressFn) -> None:
        """Wait for the chat after the media is done, as its own visible stage (a big chat takes minutes)."""
        if job is None:
            return
        if not job.task.done():
            log.info("project %s: media ready, waiting for the chat (%d messages so far)", p.id, job.messages)
        while not job.task.done():
            progress(AUDIO_END + (1 - AUDIO_END) * min(job.frac, 0.99), stage="chat", count=job.messages)
            await asyncio.wait({job.task}, timeout=0.5)
        try:
            await job.task
            p.paths.chat = CHAT_FILE
        except Exception as exc:  # noqa: BLE001 - chat is optional
            log.warning("chat download failed for %s: %s", p.id, exc)
            p.metadata.has_chat = False

    async def _download_full(self, p: Project, progress: ProgressFn, tp: ThreadProgress) -> None:
        folder = Path(p.dir)
        ffmpeg_path = require_tool("ffmpeg")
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

    def _url_job(self, project_id: str):
        async def job(progress: ProgressFn) -> None:
            p = self.store.load(project_id)
            chat_task = self._start_chat(p)

            async def body() -> None:
                await self._download_full(p, progress, ThreadProgress(progress))
                await self._finish_chat(p, chat_task, progress)

            await self._guard(p, body(), chat_task)

        return job

    def _fast_job(self, project_id: str):
        """Audio + chat only; the project is ready (and its analysis may start) without any video."""
        async def job(progress: ProgressFn) -> None:
            p = self.store.load(project_id)
            folder = Path(p.dir)
            tp = ThreadProgress(progress)
            chat_task = self._start_chat(p)

            async def body() -> None:
                progress(0.0, stage="download")
                assert p.source.url
                url, ffmpeg_path = p.source.url, require_tool("ffmpeg")
                expected = int((p.metadata.duration_s or 0) * 16_000) or None  # ~128 kbit/s
                try:
                    src = await run_in_thread(lambda c: ytdlp.download_audio(
                        url, folder, ffmpeg_path, expected, c,
                        lambda f, t, stage: tp(f * FAST_DOWNLOAD_SHARE, stage=stage, transfer=t,
                                               force=stage != "download"),
                    ))
                except EngineError as exc:
                    if exc.code not in NO_AUDIO_ONLY:
                        raise
                    log.warning("project %s: no audio-only stream (%s), downloading the full video", p.id, exc.message)
                    p.source.fast_mode, p.source.fast_fallback = False, True
                    self.store.save(p)
                    await self._download_full(p, progress, tp)
                    await self._finish_chat(p, chat_task, progress)
                    return
                info = await run_in_thread(lambda _: ffmpeg.probe(src, require_video=False))
                if not info.has_audio:
                    raise EngineError("no_audio_stream", "The video has no audio track", 422)
                p.metadata.duration_s = info.duration_s or p.metadata.duration_s
                p.status = ProjectStatus.processing
                self.store.save(p)
                start, span = FAST_DOWNLOAD_SHARE, AUDIO_END - FAST_DOWNLOAD_SHARE
                progress(start, stage="audio")
                await run_in_thread(lambda c: ffmpeg.extract_audio(
                    src, folder / AUDIO_FILE, info.duration_s, c, lambda f: tp(start + f * span, stage="audio")))
                src.unlink(missing_ok=True)  # the WAV is all the analysis needs
                p.paths.audio = AUDIO_FILE
                self.store.save(p)
                await self._finish_chat(p, chat_task, progress)

            await self._guard(p, body(), chat_task)
            if p.source.fast_mode:
                self.start_preview(project_id)

        return job

    # --- fast mode: preview video and the full video on request ----------------
    def start_preview(self, project_id: str) -> TaskInfo | None:
        """Background: the <=360p preview (moments player, thumbnails) and the poster."""
        active = self.tasks.find_active(video_ref(project_id))
        if active is not None and active.kind == PREVIEW_TASK:
            return active

        async def job(progress: ProgressFn) -> None:
            p = self.store.load(project_id)
            folder = Path(p.dir)
            assert p.source.url
            url, ffmpeg_path, tp = p.source.url, require_tool("ffmpeg"), ThreadProgress(progress)
            progress(0.0, stage="preview")
            video = await run_in_thread(lambda c: ytdlp.download_preview(
                url, folder, ffmpeg_path, c, lambda f, t, _s: tp(f * 0.97, stage="preview", transfer=t)))
            fresh = self.store.load(project_id)
            fresh.paths.preview = self.store.relativize(fresh, video)
            self.store.save(fresh, touch=False)
            try:
                duration = fresh.metadata.duration_s
                await run_in_thread(lambda c: ffmpeg.make_poster(video, folder / POSTER_FILE, duration, c))
                fresh = self.store.load(project_id)
                fresh.paths.poster = POSTER_FILE
                self.store.save(fresh, touch=False)
            except EngineError as exc:  # a missing poster must not fail the preview
                log.warning("poster failed for %s: %s", project_id, exc.message)

        return self.tasks.submit(PREVIEW_TASK, job, ref=video_ref(project_id))

    def resume_previews(self) -> None:
        """Engine start: fast-mode projects whose preview was interrupted get it again."""
        for p in self.store.list():
            if (p.source.kind == SourceKind.url and p.source.fast_mode and p.status == ProjectStatus.ready
                    and not (p.paths.preview and (Path(p.dir) / p.paths.preview).is_file())):
                try:
                    self.start_preview(p.id)
                except Exception as exc:  # noqa: BLE001 - one broken project must not stop the engine
                    log.warning("cannot resume the preview of %s: %s", p.id, exc)

    def download_full_video(self, project_id: str) -> TaskInfo:
        """Leave fast mode: fetch the whole video in the chosen quality; the pieces are removed after."""
        p = self.store.load(project_id)
        if p.source.kind != SourceKind.url or not p.source.url or not p.source.quality_id:
            raise EngineError("source_not_ready", "Only link projects can download the full video", 409)
        active = self.tasks.find_active(video_ref(project_id))
        if active is not None and active.kind == FULL_VIDEO_TASK:
            return active
        folder = Path(p.dir)
        already = sum(f.stat().st_size for f in folder.glob("source*") if f.is_file())
        expected = p.metadata.size_bytes or ytdlp.estimate_size(None, p.metadata.duration_s) or 0
        ensure_free_space(folder, max(expected - already, 0))

        async def job(progress: ProgressFn) -> None:
            cur = self.store.load(project_id)
            url, qid, ffmpeg_path, tp = cur.source.url, cur.source.quality_id, require_tool("ffmpeg"), ThreadProgress(progress)
            assert url and qid
            progress(0.0, stage="download")
            video = await run_in_thread(lambda c: ytdlp.download(
                url, qid, folder, ffmpeg_path, cur.metadata.size_bytes, c,
                lambda f, t, stage: tp(f * 0.9, stage=stage, transfer=t, force=stage != "download")))
            info = await run_in_thread(lambda _: ffmpeg.probe(video))
            if ffmpeg.is_fragmented_mp4(video):
                dst = folder / "source.indexed.mp4"
                progress(0.9, stage="index")
                await run_in_thread(lambda c: ffmpeg.remux_indexed(video, dst, info.duration_s, c, None))
                dst.replace(folder / "source.mp4")
                if video.name != "source.mp4":
                    video.unlink(missing_ok=True)
                video = folder / "source.mp4"
            fresh = self.store.load(project_id)
            fresh.paths.video = self.store.relativize(fresh, video)
            fresh.metadata.width, fresh.metadata.height, fresh.metadata.fps = info.width, info.height, info.fps
            fresh.metadata.video_codec, fresh.metadata.size_bytes = info.video_codec, info.size_bytes
            fresh.source.fast_mode, fresh.sections = False, []
            self.store.save(fresh, touch=False)
            for f in (folder / SECTIONS_DIR).glob("*"):  # the full video shows every second now
                try:
                    f.unlink(missing_ok=True)
                except OSError as exc:  # open in a render right now (Windows): harmless leftover
                    log.warning("piece %s not removed: %s", f.name, exc)
            log.info("project %s: full video downloaded, fast mode off", project_id)

        return self.tasks.submit(FULL_VIDEO_TASK, job, ref=video_ref(project_id))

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

    async def _guard(self, p: Project, body, chat_job: ChatJob | None) -> None:
        """Run the pipeline body and persist the final project status."""
        try:
            await body
        except asyncio.CancelledError:
            if chat_job:
                chat_job.task.cancel()
            p.status = ProjectStatus.cancelled
            p.task_id = None
            self.store.save(p)
            raise
        except EngineError as exc:
            if chat_job:
                chat_job.task.cancel()
            p.status = ProjectStatus.failed
            p.error = ProjectError(code=exc.code, message=exc.message)
            p.task_id = None
            self.store.save(p)
            raise
        except Exception as exc:
            if chat_job:
                chat_job.task.cancel()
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
