"""HTTP + WebSocket routes."""

from __future__ import annotations

import asyncio
import logging
import os
import secrets
from typing import Annotated, Any, Literal

from pathlib import Path

from fastapi import APIRouter, Depends, Header, Query, Request, WebSocket, WebSocketDisconnect, status
from fastapi.responses import FileResponse, PlainTextResponse

from .. import __version__
from ..errors import EngineError
from ..detect.moments import MomentService
from ..composition import assets as comp_assets
from ..composition import safezones as comp_safezones
from ..composition.service import CompositionService
from ..editor.service import EditorService
from ..subtitles import emoji as emoji_lib
from ..subtitles import styles as sub_styles
from ..analysis.pipeline import AnalysisService
from ..projects import ProjectStore
from ..schemas import (
    Compilation,
    CompilationPick,
    CompilationPicked,
    CompilationRequest,
    LookTemplate,
    TemplateApplied,
    TemplateApply,
    TemplateCreate,
    TemplateUndo,
    ClipPosts,
    PostPut,
    PostsGenerate,
    ApprovedSummary,
    ExportAllRequest,
    FitRequest,
    AiDeviceStatus,
    LabelsExportRequest,
    LabelsExportResult,
    ManualMomentCreate,
    MomentMergeRequest,
    MusicInfo,
    EmojiInfo,
    SubtitlePresetCreate,
    StreamerProfile,
    StreamerProfileUpdate,
    LlmCheckResult,
    LlmStatus,
    SecretsStatus,
    SecretsUpdate,
    CacheInfo,
    GpuView,
    MoveRequest,
    UpdateInfo,
    ExportPreset,
    ExportSettings,
    ExportState,
    StartExportRequest,
    AppSettings,
    EncoderInfo,
    PauseState,
    SettingsView,
    SystemSnapshot,
    WsSystem,
    ClipEditPut,
    ClipEditView,
    ClipTracks,
    FontInfo,
    SubtitleStyle,
    AssetUpload,
    Background,
    BannerInfo,
    BannerRemoval,
    BannerSnapshot,
    LibraryBanner,
    BatchComposition,
    ClipComposition,
    ClipCompositionView,
    SafeZonesConfig,
    ModelInfo,
    Moment,
    MomentPatch,
    MomentsResponse,
    RescoreRequest,
    AnalysisStatus,
    StartAnalysisRequest,
    CreateFromFileRequest,
    CreateFromUrlRequest,
    BatchRequest,
    BatchResponse,
    ChannelVods,
    ChannelVodsRequest,
    LibraryPage,
    LibraryQuery,
    WatchCheckResult,
    WatchedChannel,
    WatchedChannelCreate,
    WatchedChannelPatch,
    WatchView,
    DemoTaskRequest,
    ErrorResponse,
    HealthResponse,
    LinkInfo,
    ProbeLinkRequest,
    Project,
    ProjectTaskResponse,
    TaskInfo,
    ToolsStatus,
    WsHello,
    WsTaskUpdate,
)
from ..source.service import SourceService
from ..resources import governor
from ..tasks import TaskManager, demo_job, run_in_thread
from ..tools_service import tools_status, ytdlp_update_job


def _tasks(request: Request) -> TaskManager:
    return request.app.state.tasks


def _token_ok(expected: str | None, given: str | None) -> bool:
    if expected is None:
        return True
    return given is not None and secrets.compare_digest(expected, given)


def _source(request: Request) -> SourceService:
    return request.app.state.source


def _projects(request: Request) -> ProjectStore:
    return request.app.state.projects


def require_token(
    request: Request,
    x_engine_token: str | None = Header(default=None),
    token: str | None = Query(default=None, include_in_schema=False),
) -> None:
    # The query form exists for <img src> (posters), which cannot send headers.
    if not _token_ok(request.app.state.token, x_engine_token or token):
        raise EngineError("unauthorized", "Invalid engine token", status.HTTP_401_UNAUTHORIZED)


_errors = {
    400: {"model": ErrorResponse},
    401: {"model": ErrorResponse},
    404: {"model": ErrorResponse},
    409: {"model": ErrorResponse},
    503: {"model": ErrorResponse},
    507: {"model": ErrorResponse},
}
router = APIRouter(dependencies=[Depends(require_token)], responses=_errors)
log = logging.getLogger(__name__)


@router.get("/health", response_model=HealthResponse, operation_id="getHealth")
async def health() -> HealthResponse:
    return HealthResponse(version=__version__, pid=os.getpid())


@router.get("/tasks", response_model=list[TaskInfo], operation_id="listTasks")
async def list_tasks(request: Request) -> list[TaskInfo]:
    return _tasks(request).list()


@router.post("/tasks/demo", response_model=TaskInfo, operation_id="startDemoTask")
async def start_demo_task(body: DemoTaskRequest, request: Request) -> TaskInfo:
    return _tasks(request).submit("demo", demo_job(body.duration_s, body.steps))


@router.post("/tasks/{task_id}/cancel", response_model=TaskInfo, operation_id="cancelTask")
async def cancel_task(task_id: str, request: Request) -> TaskInfo:
    manager = _tasks(request)
    info = manager.get(task_id)
    if info is None:
        raise EngineError("task_not_found", f"Task {task_id} not found", 404)
    manager.cancel(task_id)
    return info


@router.post("/tasks/{task_id}/promote", response_model=TaskInfo, operation_id="promoteTask")
async def promote_task(task_id: str, request: Request) -> TaskInfo:
    """Move a queued task one place up in the job queue."""
    manager = _tasks(request)
    if manager.get(task_id) is None:
        raise EngineError("task_not_found", f"Task {task_id} not found", 404)
    if not manager.promote(task_id):
        raise EngineError("task_not_queued", "Only a waiting task can be moved", 409)
    info = manager.get(task_id)
    assert info is not None
    return info


# --- source / projects -------------------------------------------------------


@router.post("/source/probe", response_model=LinkInfo, operation_id="probeLink")
async def probe_link(body: ProbeLinkRequest, request: Request) -> LinkInfo:
    """Metadata for a Twitch / YouTube / Kick link without downloading."""
    return await _source(request).probe_link(body.url)


@router.get("/projects", response_model=list[Project], operation_id="listProjects")
async def list_projects(request: Request) -> list[Project]:
    return _projects(request).list()


@router.post("/projects/from-url", response_model=ProjectTaskResponse, operation_id="createProjectFromUrl")
async def create_project_from_url(body: CreateFromUrlRequest, request: Request) -> ProjectTaskResponse:
    return await _source(request).create_from_url(body)


@router.post("/projects/from-file", response_model=ProjectTaskResponse, operation_id="createProjectFromFile")
async def create_project_from_file(body: CreateFromFileRequest, request: Request) -> ProjectTaskResponse:
    return await _source(request).create_from_file(body)


@router.post("/channels/vods", response_model=ChannelVods, operation_id="listChannelVods")
async def list_channel_vods(body: ChannelVodsRequest, request: Request) -> ChannelVods:
    """A channel's latest past broadcasts (flat listing, nothing downloaded); marks the ones already imported."""
    return await request.app.state.batch.channel_vods(body.url, body.limit)


@router.post("/batch", response_model=BatchResponse, operation_id="queueBatch")
async def queue_batch(body: BatchRequest, request: Request) -> BatchResponse:
    """One project per link, queued in order (download, then the analysis); known VODs are skipped."""
    return await request.app.state.batch.enqueue(body)


# --- clip library ------------------------------------------------------------


@router.get("/library", response_model=LibraryPage, operation_id="searchLibrary")
async def search_library(request: Request, query: Annotated[LibraryQuery, Query()]) -> LibraryPage:
    """Every moment of every project; text matches words said in the clip. The index updates itself."""
    library = request.app.state.library
    return await run_in_thread(lambda _: library.search(query))


@router.post("/library/rebuild", response_model=LibraryPage, operation_id="rebuildLibrary")
async def rebuild_library(request: Request) -> LibraryPage:
    library = request.app.state.library
    await run_in_thread(lambda _: library.rebuild())
    return await run_in_thread(lambda _: library.search(LibraryQuery()))


# --- channel watcher ---------------------------------------------------------


@router.get("/channels", response_model=WatchView, operation_id="listWatchedChannels")
async def list_watched_channels(request: Request) -> WatchView:
    return request.app.state.watcher.view()


@router.post("/channels", response_model=WatchCheckResult, operation_id="addWatchedChannel")
async def add_watched_channel(body: WatchedChannelCreate, request: Request) -> WatchCheckResult:
    """Start watching a channel. Its current VODs are marked known; `import_latest` of them are queued now."""
    return await request.app.state.watcher.add(body)


@router.post("/channels/check-all", response_model=list[WatchCheckResult], operation_id="checkAllChannels")
async def check_all_channels(request: Request) -> list[WatchCheckResult]:
    return await request.app.state.watcher.check_all()


@router.patch("/channels/{channel_id}", response_model=WatchedChannel, operation_id="patchWatchedChannel")
async def patch_watched_channel(channel_id: str, body: WatchedChannelPatch, request: Request) -> WatchedChannel:
    return request.app.state.watcher.patch(channel_id, body)


@router.delete("/channels/{channel_id}", status_code=204, operation_id="removeWatchedChannel")
async def remove_watched_channel(channel_id: str, request: Request) -> None:
    request.app.state.watcher.remove(channel_id)


@router.post("/channels/{channel_id}/check", response_model=WatchCheckResult, operation_id="checkChannel")
async def check_channel(channel_id: str, request: Request) -> WatchCheckResult:
    return await request.app.state.watcher.check(channel_id)


@router.get("/projects/{project_id}", response_model=Project, operation_id="getProject")
async def get_project(project_id: str, request: Request) -> Project:
    return _projects(request).load(project_id)


@router.post("/projects/{project_id}/retry", response_model=ProjectTaskResponse, operation_id="retryProject")
async def retry_project(project_id: str, request: Request) -> ProjectTaskResponse:
    """Restart a failed/cancelled pipeline; downloads resume from partial files."""
    return await _source(request).retry(project_id)


@router.post("/projects/{project_id}/full-video", response_model=TaskInfo, operation_id="downloadFullVideo")
async def download_full_video(project_id: str, request: Request) -> TaskInfo:
    """Fast mode -> regular: download the whole video in the chosen quality (task ref `video:<id>`)."""
    return _source(request).download_full_video(project_id)


@router.get(
    "/projects/{project_id}/poster",
    response_class=FileResponse,
    responses={200: {"content": {"image/jpeg": {}}}},
    operation_id="getProjectPoster",
)
async def get_project_poster(project_id: str, request: Request) -> FileResponse:
    store = _projects(request)
    project = store.load(project_id)
    poster = store.resolve(project, project.paths.poster)
    if poster is None or not Path(poster).is_file():
        raise EngineError("poster_not_found", "Poster is not ready", 404)
    return FileResponse(poster, media_type="image/jpeg", headers={"Cache-Control": "no-cache"})


# --- analysis ----------------------------------------------------------------


def _analysis(request: Request) -> AnalysisService:
    return request.app.state.analysis


@router.post("/projects/{project_id}/analysis", response_model=TaskInfo, operation_id="startAnalysis")
async def start_analysis(project_id: str, body: StartAnalysisRequest, request: Request) -> TaskInfo:
    """Run (or resume) the moment-detection pipeline. Finished steps are not recomputed;
    reclassify=true asks the AI about every candidate again (e.g. after new corrections)."""
    return _analysis(request).start(project_id, body.model, body.reclassify)


@router.get("/projects/{project_id}/analysis", response_model=AnalysisStatus, operation_id="getAnalysisStatus")
async def get_analysis_status(project_id: str, request: Request) -> AnalysisStatus:
    return _analysis(request).status(project_id)


def _moments(request: Request) -> MomentService:
    return request.app.state.moments


@router.get("/projects/{project_id}/profile", response_model=StreamerProfile, operation_id="getStreamerProfile")
async def get_streamer_profile(project_id: str, request: Request) -> StreamerProfile:
    """The streamer of this project: custom emotes, typical loudness / chat speed, corrections recorded."""
    return request.app.state.profiles.get(request.app.state.projects.load(project_id))


@router.put("/projects/{project_id}/profile", response_model=StreamerProfile, operation_id="updateStreamerProfile")
async def update_streamer_profile(project_id: str, body: StreamerProfileUpdate, request: Request) -> StreamerProfile:
    """Custom emotes take effect at the next analysis (only the chat step and what follows re-run)."""
    return request.app.state.profiles.update(request.app.state.projects.load(project_id), body)


@router.get("/projects/{project_id}/moments", response_model=MomentsResponse, operation_id="listMoments")
async def list_moments(project_id: str, request: Request) -> MomentsResponse:
    return _moments(request).list(project_id)


@router.patch("/projects/{project_id}/moments/{moment_id}", response_model=Moment, operation_id="updateMoment")
async def update_moment(project_id: str, moment_id: str, body: MomentPatch, request: Request) -> Moment:
    """Select for the batch, vote, or trim start/end by hand."""
    moment = _moments(request).patch(project_id, moment_id, body)
    if moment.selected:  # fast mode: start fetching the clip's piece before Composition asks for it
        request.app.state.sections.request(project_id, [(moment.start, moment.end)])
    return moment


@router.post("/projects/{project_id}/moments/manual", response_model=Moment, operation_id="addManualMoment")
async def add_manual_moment(project_id: str, body: ManualMomentCreate, request: Request) -> Moment:
    """A moment the engine missed: a label for evaluation and a real clip for composition / export."""
    service = _moments(request)
    return await run_in_thread(lambda _: service.add_manual(project_id, body))


@router.post("/projects/{project_id}/moments/merge", response_model=Moment, operation_id="mergeMoments")
async def merge_moments(project_id: str, body: MomentMergeRequest, request: Request) -> Moment:
    """Glue two moments into one clip (the gap is cut). Deleting it (DELETE .../manual/{id}) undoes the glue."""
    service = _moments(request)
    return await run_in_thread(lambda _: service.merge(project_id, body))


@router.delete("/projects/{project_id}/moments/manual/{moment_id}", response_model=MomentsResponse,
               operation_id="deleteManualMoment")
async def delete_manual_moment(project_id: str, moment_id: str, request: Request) -> MomentsResponse:
    service = _moments(request)
    service.delete_manual(project_id, moment_id)
    return service.list(project_id)


@router.post("/projects/{project_id}/labels", response_model=LabelsExportResult, operation_id="exportLabels")
async def export_labels(project_id: str, body: LabelsExportRequest, request: Request) -> LabelsExportResult:
    """Write <project>/labels.json for `python -m streamcut_engine.eval` (npm run eval)."""
    return _moments(request).export_labels(project_id, body.reviewed_until)


@router.post("/projects/{project_id}/moments/rescore", response_model=MomentsResponse, operation_id="rescoreMoments")
async def rescore_moments(project_id: str, body: RescoreRequest, request: Request) -> MomentsResponse:
    """Re-run scoring with new weights; transcription and signals are reused."""
    if _tasks(request).find_active(project_id):
        raise EngineError("task_running", "This project is already being processed", 409)
    service = _moments(request)
    return await run_in_thread(lambda _: service.rescore_sync(project_id, body.weights, body.reset))


@router.get(
    "/projects/{project_id}/moments/{moment_id}/thumb",
    response_class=FileResponse,
    responses={200: {"content": {"image/jpeg": {}}}},
    operation_id="getMomentThumb",
)
async def get_moment_thumb(project_id: str, moment_id: str, request: Request) -> FileResponse:
    path = await _moments(request).thumbnail(project_id, moment_id)
    return FileResponse(path, media_type="image/jpeg", headers={"Cache-Control": "max-age=3600"})


# --- composition -------------------------------------------------------------


def _composition(request: Request) -> CompositionService:
    return request.app.state.composition


@router.get("/safezones", response_model=SafeZonesConfig, operation_id="getSafeZones")
async def get_safe_zones() -> SafeZonesConfig:
    return comp_safezones.config_view()


@router.get("/projects/{project_id}/composition", response_model=BatchComposition, operation_id="getComposition")
async def get_composition(project_id: str, request: Request) -> BatchComposition:
    return _composition(request).get_batch(project_id)


@router.put("/projects/{project_id}/composition", response_model=BatchComposition, operation_id="putComposition")
async def put_composition(project_id: str, body: BatchComposition, request: Request) -> BatchComposition:
    """Batch-wide settings: frame format, default layout, background, banner, safe-zone platform."""
    return _composition(request).put_batch(project_id, body)


@router.get("/projects/{project_id}/clips/{moment_id}/composition", response_model=ClipCompositionView,
            operation_id="getClipComposition")
async def get_clip_composition(project_id: str, moment_id: str, request: Request) -> ClipCompositionView:
    return await _composition(request).view(project_id, moment_id)


@router.put("/projects/{project_id}/clips/{moment_id}/composition", response_model=ClipCompositionView,
            operation_id="putClipComposition")
async def put_clip_composition(project_id: str, moment_id: str, body: ClipComposition, request: Request) -> ClipCompositionView:
    """Per-clip layout params and overlay positions (% of the frame)."""
    service = _composition(request)
    service.put_clip(project_id, moment_id, body)
    return await service.view(project_id, moment_id)


@router.post("/projects/{project_id}/clips/{moment_id}/composition/apply-all", response_model=ClipCompositionView,
             operation_id="applyClipCompositionToAll")
async def apply_clip_composition_to_all(project_id: str, moment_id: str, request: Request) -> ClipCompositionView:
    """Copy this clip's layout / crop / fit / PiP / webcam settings to every selected clip (overlays stay per clip)."""
    service = _composition(request)
    service.apply_to_all(project_id, moment_id)
    return await service.view(project_id, moment_id)


@router.get(
    "/projects/{project_id}/clips/{moment_id}/source-frame",
    response_class=FileResponse,
    responses={200: {"content": {"image/jpeg": {}}}},
    operation_id="getClipSourceFrame",
)
async def get_clip_source_frame(project_id: str, moment_id: str, request: Request, t: float = 0.0) -> FileResponse:
    """The original frame at clip time t, in display proportions (SAR and rotation applied), 960 px wide."""
    path = await _composition(request).source_frame(project_id, moment_id, max(t, 0.0))
    return FileResponse(path, media_type="image/jpeg", headers={"Cache-Control": "no-cache"})


@router.post("/projects/{project_id}/clips/{moment_id}/autocrop", response_model=ClipCompositionView,
             operation_id="autocropClip")
async def autocrop_clip(project_id: str, moment_id: str, request: Request) -> ClipCompositionView:
    """Re-run face detection for the clip (normally cached)."""
    return await _composition(request).view(project_id, moment_id, force_crop=True)


@router.get(
    "/projects/{project_id}/clips/{moment_id}/preview",
    response_class=FileResponse,
    responses={200: {"content": {"image/jpeg": {}}}},
    operation_id="getClipPreview",
)
async def get_clip_preview(
    project_id: str, moment_id: str, request: Request, t: float = 0.0, banner: bool = False, subtitles: bool = False
) -> FileResponse:
    """One composed frame at t (output seconds). Overlays are drawn by the app on top unless asked for here."""
    path = await _composition(request).preview(project_id, moment_id, max(t, 0.0), banner, subtitles)
    return FileResponse(path, media_type="image/jpeg", headers={"Cache-Control": "no-cache"})


@router.get("/backgrounds", response_model=list[Background], operation_id="listBackgrounds")
async def list_backgrounds() -> list[Background]:
    return comp_assets.list_backgrounds()


@router.post("/backgrounds", response_model=Background, operation_id="addBackground")
async def add_background(body: AssetUpload) -> Background:
    """Copy the user's image/video into the background library."""
    return await run_in_thread(lambda _: comp_assets.add_user_background(Path(body.path), body.name, body.category))


@router.get(
    "/backgrounds/{background_id}/thumb",
    response_class=FileResponse,
    responses={200: {"content": {"image/jpeg": {}}}},
    operation_id="getBackgroundThumb",
)
async def get_background_thumb(background_id: str) -> FileResponse:
    path = await run_in_thread(lambda c: comp_assets.thumbnail(background_id, c))
    return FileResponse(path, media_type="image/jpeg", headers={"Cache-Control": "max-age=3600"})


@router.delete("/projects/{project_id}/clips/{moment_id}/banner", response_model=BannerRemoval, operation_id="removeClipBanner")
async def remove_clip_banner(project_id: str, moment_id: str, request: Request,
                             scope: Literal["clip", "all"] = "clip") -> BannerRemoval:
    """Remove the banner from this clip or from every clip; files stay in the banner library. `undo` restores it."""
    service = _composition(request)
    snap, unused = await run_in_thread(lambda _: service.remove_banner(project_id, moment_id, scope))
    return BannerRemoval(view=await service.view(project_id, moment_id), undo=snap, unused_files=unused)


@router.post("/projects/{project_id}/clips/{moment_id}/banner/restore", response_model=ClipCompositionView,
             operation_id="restoreClipBanner")
async def restore_clip_banner(project_id: str, moment_id: str, body: BannerSnapshot, request: Request) -> ClipCompositionView:
    """Undo a banner removal (the `undo` snapshot it returned)."""
    service = _composition(request)
    await run_in_thread(lambda _: service.restore_banner(project_id, body))
    return await service.view(project_id, moment_id)


@router.get("/projects/{project_id}/banners", response_model=list[LibraryBanner], operation_id="listBanners")
async def list_banners(project_id: str, request: Request) -> list[LibraryBanner]:
    """The project's banner library with how often each file is used."""
    service = _composition(request)
    return await run_in_thread(lambda _: service.banner_library(project_id))


@router.delete("/projects/{project_id}/banners/{name}", response_model=list[LibraryBanner], operation_id="deleteLibraryBanner")
async def delete_library_banner(project_id: str, name: str, request: Request) -> list[LibraryBanner]:
    """Delete a banner file from the library (refused while a clip or the batch uses it)."""
    service = _composition(request)
    return await run_in_thread(lambda _: service.delete_library_banner(project_id, name))


@router.post("/projects/{project_id}/banners/{name}/use", response_model=BannerInfo, operation_id="useLibraryBanner")
async def use_library_banner(project_id: str, name: str, request: Request, moment_id: str | None = None) -> BannerInfo:
    """Use a library banner again: for one clip (moment_id) or for the whole batch."""
    service = _composition(request)
    return await run_in_thread(lambda _: service.use_library_banner(project_id, name, moment_id))


@router.post("/projects/{project_id}/banner", response_model=BannerInfo, operation_id="uploadBanner")
async def upload_banner(project_id: str, body: AssetUpload, request: Request, moment_id: str | None = None) -> BannerInfo:
    """PNG banner for the whole batch, or for one clip when moment_id is given."""
    service = _composition(request)
    return await run_in_thread(lambda _: service.upload_banner(project_id, Path(body.path), moment_id))


@router.post("/projects/{project_id}/watermark", response_model=BannerInfo, operation_id="uploadWatermark")
async def upload_watermark(project_id: str, body: AssetUpload, request: Request) -> BannerInfo:
    """PNG watermark / logo shown in every clip of the batch."""
    service = _composition(request)
    return await run_in_thread(lambda _: service.upload_watermark(project_id, Path(body.path)))


@router.delete("/projects/{project_id}/watermark", response_model=BatchComposition, operation_id="removeWatermark")
async def remove_watermark(project_id: str, request: Request) -> BatchComposition:
    service = _composition(request)
    return await run_in_thread(lambda _: service.remove_watermark(project_id))


@router.get(
    "/projects/{project_id}/assets/{name}",
    response_class=FileResponse,
    responses={200: {"content": {"image/png": {}}}},
    operation_id="getProjectAsset",
)
async def get_project_asset(project_id: str, name: str, request: Request) -> FileResponse:
    return FileResponse(_composition(request).asset_path(project_id, name), headers={"Cache-Control": "max-age=3600"})


# --- editor (stage 5) -------------------------------------------------------------


def _editor(request: Request) -> EditorService:
    return request.app.state.editor


@router.get("/subtitle-styles", response_model=list[SubtitleStyle], operation_id="listSubtitleStyles")
async def list_subtitle_styles() -> list[SubtitleStyle]:
    return sub_styles.list_styles()


@router.post("/subtitle-presets", response_model=SubtitleStyle, operation_id="createSubtitlePreset")
async def create_subtitle_preset(body: SubtitlePresetCreate) -> SubtitleStyle:
    """Save a style + overrides as the user's own preset (shared by all projects)."""
    return sub_styles.save_preset(body)


@router.delete("/subtitle-presets/{preset_id}", response_model=list[SubtitleStyle], operation_id="deleteSubtitlePreset")
async def delete_subtitle_preset(preset_id: str) -> list[SubtitleStyle]:
    """Delete a saved preset; returns all styles. Clips that used it fall back to the default style."""
    sub_styles.delete_preset(preset_id)
    return sub_styles.list_styles()


@router.get("/emoji", response_model=list[EmojiInfo], operation_id="listEmoji")
async def list_emoji() -> list[EmojiInfo]:
    """Emoji the dictionary can place (and the cue editor offers); Twemoji, CC BY 4.0."""
    return emoji_lib.available()


@router.get("/emoji/{file}", response_class=FileResponse, responses={200: {"content": {"image/png": {}}}},
            operation_id="getEmojiImage")
async def get_emoji_image(file: str) -> FileResponse:
    return FileResponse(emoji_lib.emoji_path(file), headers={"Cache-Control": "max-age=86400"})


@router.get("/fonts", response_model=list[FontInfo], operation_id="listFonts")
async def list_fonts() -> list[FontInfo]:
    """Bundled fonts (Cyrillic): the editor preview loads the same files libass uses for the export."""
    return sub_styles.list_fonts()


@router.get(
    "/fonts/{name}",
    response_class=FileResponse,
    responses={200: {"content": {"font/ttf": {}}}},
    operation_id="getFont",
)
async def get_font(name: str) -> FileResponse:
    return FileResponse(sub_styles.font_path(name), media_type="font/ttf", headers={"Cache-Control": "max-age=86400"})


@router.get("/projects/{project_id}/clips/{moment_id}/edit", response_model=ClipEditView, operation_id="getClipEdit")
async def get_clip_edit(project_id: str, moment_id: str, request: Request) -> ClipEditView:
    return await _editor(request).view(project_id, moment_id)


@router.get("/projects/{project_id}/tracks", response_model=ClipTracks, operation_id="getTracks")
async def get_tracks(project_id: str, request: Request, start: float = Query(ge=0),
                     end: float = Query(gt=0)) -> ClipTracks:
    """Editor timeline tracks for a source range: waveform, chat activity, word boundaries (max 15 min)."""
    return await _editor(request).tracks(project_id, start, end)


@router.put("/projects/{project_id}/clips/{moment_id}/edit", response_model=ClipEditView, operation_id="putClipEdit")
async def put_clip_edit(project_id: str, moment_id: str, body: ClipEditPut, request: Request) -> ClipEditView:
    """Subtitle phrases, style, cuts, banner timing; start/end move the clip bounds (trim)."""
    return await _editor(request).put(project_id, moment_id, body)


@router.get(
    "/projects/{project_id}/clips/{moment_id}/subtitles.ass",
    response_class=PlainTextResponse,
    responses={200: {"content": {"text/plain": {}}}},
    operation_id="getClipSubtitles",
)
async def get_clip_subtitles(project_id: str, moment_id: str, request: Request) -> PlainTextResponse:
    """The exact ASS script the export burns in (output time, after cuts)."""
    text = await _editor(request).ass_text(project_id, moment_id)
    return PlainTextResponse(text, headers={"Cache-Control": "no-cache"})


@router.post("/projects/{project_id}/clips/{moment_id}/proxy", response_model=ClipEditView, operation_id="ensureClipProxy")
async def ensure_clip_proxy(project_id: str, moment_id: str, request: Request) -> ClipEditView:
    """Start building the editor's preview video (composition + cuts, without overlays) unless cached."""
    return await _editor(request).ensure_proxy(project_id, moment_id)


@router.post("/projects/{project_id}/clips/{moment_id}/render", response_model=TaskInfo, operation_id="renderClip")
async def render_clip(project_id: str, moment_id: str, request: Request) -> TaskInfo:
    """Test render of the full clip with subtitles and banner into <project>/renders/ (queue: stage 6)."""
    return _editor(request).render(project_id, moment_id)


# --- settings, system, pause (stage 6) ------------------------------------------


@router.get("/settings", response_model=SettingsView, operation_id="getSettings")
async def get_settings(request: Request) -> SettingsView:
    return request.app.state.settings.view()


@router.put("/settings", response_model=SettingsView, operation_id="putSettings")
async def put_settings(body: AppSettings, request: Request) -> SettingsView:
    """Saved to settings.json and applied at once (limits act on running ffmpeg too)."""
    store = request.app.state.settings
    store.put(body)
    return store.view()


@router.get("/ai-device", response_model=AiDeviceStatus, operation_id="getAiDevice")
async def get_ai_device() -> AiDeviceStatus:
    """GPU for Whisper: NVIDIA GPU present, CUDA libraries downloaded, what the last analysis used."""
    from ..models import CATALOG, cuda

    count = await run_in_thread(lambda _c: cuda.device_count())
    spec = CATALOG.get(cuda.RUNTIME_ID)
    return AiDeviceStatus(supported=cuda.supported(), cuda_devices=count, runtime_installed=cuda.runtime_installed(),
                          runtime_bytes=spec.approx_bytes if spec else 0, last_device=cuda.last_used["device"],
                          last_error=cuda.last_used["error"])


@router.put("/secrets", response_model=SecretsStatus, operation_id="putSecrets")
async def put_secrets(body: SecretsUpdate, request: Request) -> SecretsStatus:
    """The user's API key from the app's encrypted store: kept in memory only, never logged or saved."""
    keys = request.app.state.llm_keys
    keys.set(body.llm_api_key)
    return SecretsStatus(llm_key_set=keys.is_set)


@router.get("/secrets", response_model=SecretsStatus, operation_id="getSecrets")
async def get_secrets(request: Request) -> SecretsStatus:
    return SecretsStatus(llm_key_set=request.app.state.llm_keys.is_set)


@router.post("/llm/check", response_model=LlmCheckResult, operation_id="checkLlm")
async def check_llm(request: Request) -> LlmCheckResult:
    """One free call (list models) to the chosen provider: does the key work?"""
    from .. import llm

    settings = request.app.state.settings.current
    return await run_in_thread(lambda _c: llm.check(settings, request.app.state.llm_keys))


@router.get("/llm/status", response_model=LlmStatus, operation_id="getLlmStatus")
async def get_llm_status(request: Request) -> LlmStatus:
    """Which classifier is active (local Ollama, a cloud provider or rules only) and why."""
    from .. import llm

    settings = request.app.state.settings.current
    return (await run_in_thread(lambda _c: llm.resolve(settings, request.app.state.llm_keys)))[1]


@router.post("/llm/ollama/pull", response_model=TaskInfo, operation_id="pullOllamaModel")
async def pull_ollama_model(request: Request) -> TaskInfo:
    """Download the configured Ollama model through the local Ollama server, with byte progress."""
    from .. import llm
    from ..models import TransferMeter
    from ..schemas import TaskTransfer
    from ..tasks import ThreadProgress

    settings = request.app.state.settings.current
    manager = _tasks(request)
    ref = f"ollama:{settings.ollama_model}"
    active = manager.find_active(ref)
    if active:
        return active

    async def job(progress) -> None:
        tp = ThreadProgress(progress)
        progress(0.0, stage="models")
        meter = TransferMeter()

        def cb(done: int, total: int | None) -> None:
            speed, eta = meter.update(done, total)
            tp(done / total if total else 0.0, stage="models",
               transfer=TaskTransfer(downloaded_bytes=done, total_bytes=total, speed_bps=speed, eta_s=eta))

        await run_in_thread(lambda cancel: llm.ollama_pull(settings, cancel, cb))

    return manager.submit("model_download", job, ref=ref)


@router.get("/system", response_model=SystemSnapshot, operation_id="getSystem")
async def get_system(request: Request) -> SystemSnapshot:
    """Latest snapshot of the background monitor (sampled every 1.5 s)."""
    return request.app.state.monitor.latest()


@router.post("/system/pause", response_model=PauseState, operation_id="pauseProcessing")
async def pause_processing() -> PauseState:
    """Suspend all processing (ffmpeg processes and analysis workers) until resumed."""
    governor.pause()
    return PauseState(paused=True)


@router.post("/system/resume", response_model=PauseState, operation_id="resumeProcessing")
async def resume_processing() -> PauseState:
    governor.resume()
    return PauseState(paused=False)


@router.get("/encoders", response_model=list[EncoderInfo], operation_id="listEncoders")
async def list_encoders() -> list[EncoderInfo]:
    """Hardware encoders are probed once per session (a short synthetic encode)."""
    from ..media.encoders import list_encoders as probe_all

    return await run_in_thread(lambda _: probe_all())


@router.get("/gpus", response_model=GpuView, operation_id="listGpus")
async def list_gpus(request: Request) -> GpuView:
    """Video adapters (integrated / discrete) and the encoder that auto mode picks with the current GPU choice."""
    from ..media import encoders, gpus

    st = request.app.state.settings.current
    adapters = await run_in_thread(lambda _: gpus.list_gpus())
    enc = await run_in_thread(lambda _: encoders.select("h264", st.encoder, st.gpu))
    return GpuView(adapters=adapters, encoder=enc.label)


@router.get("/cache", response_model=CacheInfo, operation_id="getCache")
async def get_cache(request: Request) -> CacheInfo:
    from .. import cache

    root = Path(request.app.state.projects.root)
    total, files = await run_in_thread(lambda _: cache.size(root))
    return CacheInfo(path=str(cache.shared_dir() or root), bytes=total, files=files)


@router.post("/cache/clear", response_model=CacheInfo, operation_id="clearCache")
async def clear_cache(request: Request) -> CacheInfo:
    """Delete regenerable files only: preview frames, editor proxies, thumbnails, ASS files (analysis is kept)."""
    from .. import cache

    root = Path(request.app.state.projects.root)
    await run_in_thread(lambda _: cache.clear(root))
    total, files = await run_in_thread(lambda _: cache.size(root))
    return CacheInfo(path=str(cache.shared_dir() or root), bytes=total, files=files)


@router.post("/folders/move", response_model=TaskInfo, operation_id="changeFolder")
async def change_folder(body: MoveRequest, request: Request) -> TaskInfo:
    """Change the projects / cache / export folder, moving the existing data there or not."""
    from ..folders import change_folder_job

    manager = _tasks(request)
    if any(t.status in ("queued", "running") for t in manager.list()):
        raise EngineError("busy", "Wait until the running tasks finish", 409)
    return manager.submit("move", change_folder_job(request.app, body), ref="folders")


@router.get("/updates/check", response_model=UpdateInfo, operation_id="checkUpdates")
async def check_updates(request: Request) -> UpdateInfo:
    from ..updates import check

    channel = request.app.state.settings.current.update_channel
    return await run_in_thread(lambda _: check(channel))


@router.get("/projects/{project_id}/clips/{moment_id}/proxy-file", operation_id="getProxyFile")
async def get_proxy_file(project_id: str, moment_id: str, key: str, request: Request) -> dict[str, str]:
    """Absolute path of a ready proxy (for the app's media protocol; the cache folder may be shared)."""
    return {"path": str(_editor(request).proxy_file(project_id, moment_id, key))}


@router.post("/projects/{project_id}/music", response_model=MusicInfo, operation_id="uploadMusic")
async def upload_music(project_id: str, body: AssetUpload, request: Request) -> MusicInfo:
    """Copy the user's music file (mp3/wav/m4a/aac/ogg/flac/opus) into the project's assets."""
    service = _editor(request)
    return await run_in_thread(lambda _: service.upload_music(project_id, Path(body.path)))


@router.post("/projects/{project_id}/clips/{moment_id}/music/apply-all", response_model=ClipEditView,
             operation_id="applyClipMusicToAll")
async def apply_clip_music_to_all(project_id: str, moment_id: str, request: Request) -> ClipEditView:
    """Copy this clip's background music settings to every selected clip."""
    service = _editor(request)
    service.apply_music_all(project_id, moment_id)
    return await service.view(project_id, moment_id)


@router.get("/projects/{project_id}/music-file", operation_id="getMusicFile")
async def get_music_file(project_id: str, name: str, request: Request) -> dict[str, str]:
    """Absolute path of a music asset (for the app's media protocol)."""
    path = _composition(request).asset_path(project_id, name)
    if not path.name.startswith("music-"):
        raise EngineError("asset_not_found", f"Asset {name} is not music", 404)
    return {"path": str(path)}


# --- export (stage 6) -------------------------------------------------------------


def _export(request: Request):
    return request.app.state.export


@router.get("/export-presets", response_model=list[ExportPreset], operation_id="listExportPresets")
async def list_export_presets() -> list[ExportPreset]:
    from ..export.command import load_presets

    return load_presets()


@router.get("/projects/{project_id}/export/settings", response_model=ExportSettings, operation_id="getExportSettings")
async def get_export_settings(project_id: str, request: Request) -> ExportSettings:
    return _export(request).get_settings(project_id)


@router.put("/projects/{project_id}/export/settings", response_model=ExportSettings, operation_id="putExportSettings")
async def put_export_settings(project_id: str, body: ExportSettings, request: Request) -> ExportSettings:
    return _export(request).put_settings(project_id, body)


@router.get("/projects/{project_id}/export", response_model=ExportState, operation_id="getExportState")
async def get_export_state(project_id: str, request: Request) -> ExportState:
    return _export(request).state(project_id)


@router.post("/projects/{project_id}/export", response_model=ExportState, operation_id="startExport")
async def start_export(project_id: str, body: StartExportRequest, request: Request) -> ExportState:
    """Render the batch into the export folder (one task; per-clip progress in TaskInfo.items)."""
    return _export(request).start(project_id, body.moment_ids)


@router.post("/projects/{project_id}/export/resume", response_model=ExportState, operation_id="resumeExport")
async def resume_export(project_id: str, request: Request) -> ExportState:
    """Continue an export interrupted by closing the app (only unfinished clips)."""
    return _export(request).resume(project_id)


@router.post("/projects/{project_id}/export/{moment_id}/cancel", response_model=ExportState, operation_id="cancelExportClip",
             description="`moment_id` is the job key: the moment id, or <moment>@<platform> for several platforms")
async def cancel_export_clip(project_id: str, moment_id: str, request: Request) -> ExportState:
    return _export(request).cancel_job(project_id, moment_id)


@router.post("/projects/{project_id}/export/{moment_id}/retry", response_model=ExportState, operation_id="retryExportClip")
async def retry_export_clip(project_id: str, moment_id: str, request: Request) -> ExportState:
    return _export(request).retry_job(project_id, moment_id)


@router.post("/projects/{project_id}/clips/{moment_id}/fit", response_model=ExportState, operation_id="fitClipToLimit")
async def fit_clip_to_limit(project_id: str, moment_id: str, body: FitRequest, request: Request) -> ExportState:
    """«Trim to the limit»: the clip ends in the last pause between words that fits max_s."""
    return _export(request).fit(project_id, moment_id, body.max_s)


# --- look templates (phase 5) -------------------------------------------------


def _templates(request: Request):
    return request.app.state.templates


@router.get("/templates", response_model=list[LookTemplate], operation_id="listTemplates")
async def list_templates(request: Request) -> list[LookTemplate]:
    return _templates(request).list()


@router.post("/templates", response_model=LookTemplate, operation_id="createTemplate")
async def create_template(body: TemplateCreate, request: Request) -> LookTemplate:
    """Save the clip's look (chosen parts); its files are copied, a preview frame becomes the thumbnail."""
    templates = _templates(request)
    t = await run_in_thread(lambda _: templates.create(body))
    try:
        frame = await request.app.state.composition.preview(body.project_id, body.moment_id, 1.0,
                                                            with_banner=True, with_subtitles=True)
        t = templates.set_thumb(t.id, frame)
    except Exception as exc:  # noqa: BLE001 - no thumbnail (video piece not downloaded yet, ...) is fine
        log.info("template %s saved without a thumbnail: %s", t.id, exc)
    return t


@router.delete("/templates/{template_id}", response_model=list[LookTemplate], operation_id="deleteTemplate")
async def delete_template(template_id: str, request: Request) -> list[LookTemplate]:
    return _templates(request).delete(template_id)


@router.get("/templates/{template_id}/thumb", response_class=FileResponse,
            responses={200: {"content": {"image/jpeg": {}}}}, operation_id="getTemplateThumb")
async def get_template_thumb(template_id: str, request: Request) -> FileResponse:
    path = _templates(request).thumb_path(template_id)
    if not path.is_file():
        raise EngineError("template_not_found", "No thumbnail", 404)
    return FileResponse(path, media_type="image/jpeg", headers={"Cache-Control": "max-age=3600"})


@router.post("/projects/{project_id}/templates/{template_id}/apply", response_model=TemplateApplied,
             operation_id="applyTemplate")
async def apply_template(project_id: str, template_id: str, body: TemplateApply, request: Request) -> TemplateApplied:
    """Apply a look to one clip or to the batch + every selected clip; `undo` puts the old look back."""
    templates = _templates(request)
    return await run_in_thread(lambda _: templates.apply(project_id, template_id, body))


@router.post("/projects/{project_id}/templates/restore", status_code=204, operation_id="restoreTemplate")
async def restore_template(project_id: str, body: TemplateUndo, request: Request) -> None:
    _templates(request).restore(project_id, body)


# --- compilations (phase 5) ----------------------------------------------------


def _compilations(request: Request):
    return request.app.state.compilations


@router.get("/compilations", response_model=list[Compilation], operation_id="listCompilations")
async def list_compilations(request: Request) -> list[Compilation]:
    """Built and running compilations, newest first."""
    return _compilations(request).list()


@router.post("/compilations/pick", response_model=CompilationPicked, operation_id="pickCompilation")
async def pick_compilation(body: CompilationPick, request: Request) -> CompilationPicked:
    """«Build the best»: the top clips of the library by score within the total length."""
    service = _compilations(request)
    return await run_in_thread(lambda _: service.pick(body))


@router.post("/compilations", response_model=Compilation, operation_id="startCompilation")
async def start_compilation(body: CompilationRequest, request: Request) -> Compilation:
    """Render the clips (export path) and join them into one video with chapters; a task in the export lane."""
    service = _compilations(request)
    return service.start(body)  # on the event loop: it submits the task


@router.delete("/compilations/{compilation_id}", response_model=list[Compilation], operation_id="deleteCompilation")
async def delete_compilation(compilation_id: str, request: Request) -> list[Compilation]:
    """Forget a finished compilation (its files stay on disk)."""
    return _compilations(request).delete(compilation_id)


def _posts(request: Request):
    return request.app.state.posts


@router.get("/projects/{project_id}/clips/{moment_id}/posts", response_model=ClipPosts, operation_id="getClipPosts")
async def get_clip_posts(project_id: str, moment_id: str, request: Request) -> ClipPosts:
    """Title / caption / hashtags per platform (saved drafts, else fresh template drafts; nothing is written)."""
    posts = _posts(request)
    return await run_in_thread(lambda _: posts.get(project_id, moment_id))


@router.post("/projects/{project_id}/clips/{moment_id}/posts/generate", response_model=ClipPosts,
             operation_id="generateClipPosts")
async def generate_clip_posts(project_id: str, moment_id: str, body: PostsGenerate, request: Request) -> ClipPosts:
    """New drafts from the local model (Ollama) if available, else templates; edited drafts stay unless force."""
    posts = _posts(request)
    return await run_in_thread(lambda _: posts.generate(project_id, moment_id, body))


@router.put("/projects/{project_id}/clips/{moment_id}/posts/{platform}", response_model=ClipPosts,
            operation_id="putClipPost")
async def put_clip_post(project_id: str, moment_id: str, platform: str, body: PostPut, request: Request) -> ClipPosts:
    posts = _posts(request)
    return await run_in_thread(lambda _: posts.put(project_id, moment_id, platform, body))


@router.get("/exports/approved", response_model=ApprovedSummary, operation_id="approvedClips")
async def approved_clips(request: Request) -> ApprovedSummary:
    """Selected clips of every ready project and how many files each still needs."""
    export = _export(request)
    return await run_in_thread(lambda _: export.approved())


@router.post("/exports/all", response_model=ApprovedSummary, operation_id="exportAllApproved")
async def export_all_approved(body: ExportAllRequest, request: Request) -> ApprovedSummary:
    """One export per project with unexported selected clips; they run one after another."""
    return _export(request).export_all(body.targets)


# --- models ------------------------------------------------------------------


@router.get("/models", response_model=list[ModelInfo], operation_id="listModels")
async def list_models() -> list[ModelInfo]:
    from ..models import CATALOG, is_installed

    return [ModelInfo(id=m.id, kind=m.kind, approx_bytes=m.approx_bytes, installed=is_installed(m.id)) for m in CATALOG.values()]


@router.post("/models/{model_id}/download", response_model=TaskInfo, operation_id="downloadModel")
async def download_model(model_id: str, request: Request) -> TaskInfo:
    """Fetch a model ahead of time (e.g. whisper-medium) with byte progress."""
    from ..models import CATALOG, TransferMeter, ensure_model
    from ..schemas import TaskTransfer
    from ..tasks import ThreadProgress

    if model_id not in CATALOG:
        raise EngineError("model_not_found", f"Unknown model {model_id}", 404)
    from ..models import cuda

    if model_id == cuda.RUNTIME_ID and not cuda.supported():
        raise EngineError("cuda_unsupported", "CUDA for analysis is available on Windows only", 400)
    manager = _tasks(request)
    ref = f"model:{model_id}"
    active = manager.find_active(ref)
    if active:
        return active

    async def job(progress) -> None:
        tp = ThreadProgress(progress)
        progress(0.0, stage="models")
        meter = TransferMeter()

        def cb(done: int, total: int | None) -> None:
            speed, eta = meter.update(done, total)
            tp(done / total if total else 0.0, stage="models",
               transfer=TaskTransfer(downloaded_bytes=done, total_bytes=total, speed_bps=speed, eta_s=eta))

        await run_in_thread(lambda cancel: ensure_model(model_id, cancel, cb))

    return manager.submit("model_download", job, ref=ref)


# --- tools -------------------------------------------------------------------


@router.get("/tools", response_model=ToolsStatus, operation_id="getToolsStatus")
async def get_tools_status(request: Request) -> ToolsStatus:
    return tools_status(_projects(request).root, getattr(request.app.state, "ytdlp_latest", None))


@router.post("/tools/ytdlp/update", response_model=TaskInfo, operation_id="updateYtdlp")
async def update_ytdlp(request: Request) -> TaskInfo:
    manager = _tasks(request)
    active = manager.find_active("tools:ytdlp")
    if active:
        return active
    return manager.submit("ytdlp_update", ytdlp_update_job, ref="tools:ytdlp")


ws_router = APIRouter()


@ws_router.websocket("/ws")
async def events(ws: WebSocket) -> None:
    """Server -> client event stream. Messages: WsHello, then WsTaskUpdate."""
    if not _token_ok(ws.app.state.token, ws.query_params.get("token")):
        await ws.close(code=status.WS_1008_POLICY_VIOLATION)
        return
    manager: TaskManager = ws.app.state.tasks
    queue = manager.subscribe()
    events = ws.app.state.events.subscribe()
    receiver: asyncio.Task[None] | None = None
    try:
        await ws.accept()
        hello = WsHello(version=__version__, tasks=manager.list())
        await ws.send_text(hello.model_dump_json())
        receiver = asyncio.create_task(_drain(ws))
        ticker = asyncio.create_task(_system_snapshot(ws, delay=0.0))
        getter = asyncio.create_task(queue.get())
        event = asyncio.create_task(events.get())
        while not receiver.done():
            done, _ = await asyncio.wait({getter, receiver, ticker, event}, return_when=asyncio.FIRST_COMPLETED)
            if getter in done:
                await ws.send_text(WsTaskUpdate(task=getter.result()).model_dump_json())
                getter = asyncio.create_task(queue.get())
            if event in done:
                await ws.send_text(event.result().model_dump_json())
                event = asyncio.create_task(events.get())
            if ticker in done:
                snap = ticker.result()
                if snap is not None:
                    await ws.send_text(WsSystem(system=snap).model_dump_json())
                ticker = asyncio.create_task(_system_snapshot(ws, delay=SYSTEM_PUSH_S))
        getter.cancel()
        ticker.cancel()
        event.cancel()
    except (WebSocketDisconnect, RuntimeError):
        pass  # client went away mid-send
    finally:
        manager.unsubscribe(queue)
        ws.app.state.events.unsubscribe(events)
        if receiver is not None:
            receiver.cancel()


SYSTEM_PUSH_S = 1.5


async def _system_snapshot(ws: WebSocket, delay: float) -> SystemSnapshot | None:
    """The monitor thread samples; the stream only forwards its latest snapshot."""
    await asyncio.sleep(delay)
    try:
        return ws.app.state.monitor.latest()
    except Exception:  # noqa: BLE001 - metrics must never break the event stream
        return None


async def _drain(ws: WebSocket) -> None:
    """Consume client frames; returns when the client disconnects."""
    try:
        while True:
            await ws.receive_text()
    except WebSocketDisconnect:
        return
