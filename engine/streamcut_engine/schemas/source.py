"""Source stage models: link probing, local media info, projects."""

from __future__ import annotations

from enum import Enum
from typing import Literal

from pydantic import BaseModel, Field

from .composition import BatchComposition, ClipComposition
from .editor import ClipEdit
from .export import ExportSettings
from .posts import PostDraft
from .tasks import TaskInfo


class Platform(str, Enum):
    twitch = "twitch"
    youtube = "youtube"
    kick = "kick"


class LinkKind(str, Enum):
    vod = "vod"
    clip = "clip"
    video = "video"
    live = "live"
    channel = "channel"


class ProbeLinkRequest(BaseModel):
    url: str = Field(min_length=1, max_length=2048)


class QualityOption(BaseModel):
    id: str = Field(description="Opaque yt-dlp format selector")
    label: str = Field(description="e.g. 1080p60")
    height: int
    fps: int | None = None
    size_bytes: int | None = None
    size_is_approx: bool = False


class LinkInfo(BaseModel):
    url: str
    platform: Platform
    kind: LinkKind
    video_id: str
    start_s: float | None = Field(default=None, description="Timecode from the link, if any")
    title: str
    channel: str | None = None
    duration_s: float | None = None
    thumbnail_url: str | None = None
    has_chat: bool = False
    published_at: float | None = Field(default=None, description="When the VOD was published (epoch seconds)")
    category: str | None = Field(default=None, description="Game / stream category, when the platform gives one")
    qualities: list[QualityOption]


class MediaInfo(BaseModel):
    path: str
    container: str | None = None
    duration_s: float
    size_bytes: int
    width: int | None = None
    height: int | None = None
    fps: float | None = None
    video_codec: str | None = None
    audio_codec: str | None = None
    audio_channels: int | None = None
    audio_sample_rate: int | None = None
    has_audio: bool


# --- projects ---------------------------------------------------------------


class ProjectStatus(str, Enum):
    created = "created"
    downloading = "downloading"
    processing = "processing"
    ready = "ready"
    failed = "failed"
    cancelled = "cancelled"
    interrupted = "interrupted"


class SourceKind(str, Enum):
    url = "url"
    file = "file"


class ProjectSource(BaseModel):
    kind: SourceKind
    url: str | None = None
    platform: Platform | None = None
    video_id: str | None = None
    quality_id: str | None = None
    quality_label: str | None = None
    file_path: str | None = Field(default=None, description="Original file (imported in place, not copied)")
    fast_mode: bool = Field(
        default=False, description="Links: audio + chat first, the video only in pieces for the selected clips"
    )
    fast_fallback: bool = Field(
        default=False, description="Fast mode was asked for, but the platform has no separate audio: full download"
    )


class ProjectMetadata(BaseModel):
    title: str
    channel: str | None = None
    duration_s: float | None = None
    thumbnail_url: str | None = None
    width: int | None = None
    height: int | None = None
    fps: float | None = None
    video_codec: str | None = None
    audio_codec: str | None = None
    container: str | None = None
    size_bytes: int | None = None
    has_chat: bool = False
    published_at: float | None = Field(
        default=None, description="VOD publish time (epoch seconds); a local file's modification time"
    )
    category: str | None = Field(default=None, description="Game / stream category, when known")


class ProjectPaths(BaseModel):
    """Relative to the project folder when inside it, absolute otherwise."""

    video: str | None = None
    audio: str | None = None
    chat: str | None = None
    poster: str | None = None
    preview: str | None = Field(default=None, description="Fast mode: light <=360p video (moments player, thumbnails)")


class VideoSection(BaseModel):
    """Fast mode: a downloaded piece of the source video in the selected quality."""

    file: str = Field(description="Relative to the project folder")
    start: float = Field(description="Source second at the piece's 0 (measured by matching its audio)")
    end: float = Field(description="Source second where the piece ends")
    size_bytes: int = 0


class ProjectError(BaseModel):
    code: str
    message: str


class AnalysisState(str, Enum):
    running = "running"
    done = "done"
    failed = "failed"
    cancelled = "cancelled"
    interrupted = "interrupted"


class WhisperModelName(str, Enum):
    small = "small"
    medium = "medium"
    turbo = "turbo"


class StepPerf(BaseModel):
    seconds: float
    device: str | None = Field(default=None, description="cuda / cpu / llm model name")
    rtf: float | None = Field(default=None, description="Media seconds per wall second (x realtime)")


class AnalysisPerf(BaseModel):
    """Performance of the last analysis run (only the steps that actually ran)."""

    media_s: float
    total_s: float
    peak_rss_mb: float | None = Field(default=None, description="Peak memory of the engine process during the run")
    model: str | None = None
    batch_size: int | None = None
    steps: dict[str, StepPerf] = Field(default_factory=dict)


class ProjectAnalysis(BaseModel):
    status: AnalysisState
    model: WhisperModelName = WhisperModelName.small
    language: str | None = None
    task_id: str | None = None
    started_at: float | None = None
    finished_at: float | None = None
    error: ProjectError | None = None
    timings: dict[str, float] = Field(default_factory=dict, description="Seconds spent per step in the last run")
    perf: AnalysisPerf | None = None


class MomentCategory(str, Enum):
    funny = "funny"
    rage = "rage"
    sad = "sad"
    hype = "hype"
    wholesome = "wholesome"


class MomentEdit(BaseModel):
    """User changes to a detected moment (kept across re-scoring)."""

    selected: bool = False
    vote: int = Field(default=0, ge=-1, le=1, description="-1 / 0 / +1")
    start: float | None = None
    end: float | None = None
    category: MomentCategory | None = Field(default=None, description="User override of the detected category")


class ManualMoment(BaseModel):
    """A moment the engine missed, marked by the editor (a label for evaluation and a real clip)."""

    id: str
    start: float
    end: float
    category: MomentCategory
    title: str = ""
    merged_from: list[str] = Field(default_factory=list, description="Two moments glued into this clip (not a label)")
    peak: float | None = Field(default=None, description="Thumbnail time; null = the middle")


class ManualMomentCreate(BaseModel):
    start: float = Field(ge=0)
    end: float = Field(gt=0)
    category: MomentCategory
    title: str | None = Field(default=None, max_length=120, description="Default: a phrase from the transcript")


class MomentMergeRequest(BaseModel):
    ids: list[str] = Field(min_length=2, max_length=2, description="Two moments to glue into one clip")


class LabelsExportRequest(BaseModel):
    reviewed_until: float | None = Field(default=None, ge=0, description="Watched up to (s); default: the whole VOD")


class LabelsExportResult(BaseModel):
    path: str
    positives: int = Field(description="Confirmed, relabeled, selected and missed moments")
    rejected: int
    reviewed_until: float


class Project(BaseModel):
    schema_version: int = 1
    id: str = Field(description="Project folder name")
    name: str
    dir: str = Field(description="Absolute project folder path")
    created_at: float
    updated_at: float
    status: ProjectStatus
    source: ProjectSource
    metadata: ProjectMetadata
    paths: ProjectPaths = Field(default_factory=ProjectPaths)
    sections: list[VideoSection] = Field(default_factory=list, description="Fast mode: downloaded video pieces")
    error: ProjectError | None = None
    task_id: str | None = None
    auto_analyze: bool = Field(default=False, description="Queue the analysis as soon as the source is ready")
    analysis: ProjectAnalysis | None = None
    moment_edits: dict[str, MomentEdit] = Field(default_factory=dict, description="By moment id")
    manual_moments: list[ManualMoment] = Field(default_factory=list, description="Missed moments marked by hand")
    scoring_overrides: dict[str, dict[str, float]] = Field(
        default_factory=dict, description="category -> signal -> points, merged over scoring.yaml"
    )
    composition: BatchComposition = Field(default_factory=BatchComposition)
    clip_compositions: dict[str, ClipComposition] = Field(default_factory=dict, description="By moment id")
    clip_edits: dict[str, ClipEdit] = Field(default_factory=dict, description="Editor changes by moment id")
    clip_posts: dict[str, dict[str, PostDraft]] = Field(
        default_factory=dict, description="Titles / captions / hashtags by moment id, then platform"
    )
    export: ExportSettings = Field(default_factory=ExportSettings)


class MomentReason(BaseModel):
    signal: str
    label: str = Field(description="Human-readable, e.g. «Чат ×4 к среднему»")
    points: int


class Moment(BaseModel):
    id: str
    start: float
    end: float
    peak: float
    auto_start: float = Field(description="Detected bounds (start/end may be edited by the user)")
    auto_end: float
    score: int = Field(ge=0, le=100)
    category: MomentCategory = Field(description="Effective category (the user's override, if any)")
    auto_category: MomentCategory = Field(description="Category detected by the engine")
    secondary: MomentCategory | None = None
    scores: dict[str, int]
    reasons: list[MomentReason]
    tags: list[str]
    title: str
    hook: bool = False
    selected: bool = False
    vote: int = 0
    edited: bool = False
    confidence: float = Field(default=0.0, ge=0, le=1, description="How sure the classifier is (0..1)")
    needs_review: bool = Field(default=False, description="Low confidence or a sanity flag: check by hand")
    flags: list[str] = Field(default_factory=list, description="sanity_downgrade | no_laughter")
    source: Literal["rules", "llm", "manual"] = Field(default="rules", description="Who decided the category")
    reasoning: str | None = Field(default=None, description="The AI's short explanation")
    virality: int | None = Field(default=None, ge=0, le=100, description="The AI's virality estimate")
    merged_from: list[str] = Field(default_factory=list, description="Glued from these moments (the gap is a cut)")


class MomentsResponse(BaseModel):
    project_id: str
    ready: bool = Field(description="Scoring has been run")
    has_chat: bool = False
    classifier: str | None = Field(default=None, description="AI model that classified the moments, None = rules")
    moments: list[Moment]


class MomentPatch(BaseModel):
    selected: bool | None = None
    vote: int | None = Field(default=None, ge=-1, le=1)
    start: float | None = Field(default=None, ge=0)
    end: float | None = Field(default=None, ge=0)
    reset_bounds: bool = False
    category: MomentCategory | None = Field(default=None, description="Override; the detected category clears it")


class RescoreRequest(BaseModel):
    weights: dict[str, dict[str, float]] | None = Field(
        default=None, description="category -> signal -> points; null keeps the saved overrides"
    )
    reset: bool = Field(default=False, description="Drop saved overrides (back to scoring.yaml)")


class StartAnalysisRequest(BaseModel):
    model: WhisperModelName | None = Field(default=None, description="Default: engine config (small)")
    reclassify: bool = Field(default=False, description="Ask the AI again about every candidate (new corrections)")


class StreamerProfile(BaseModel):
    id: str = Field(description='"<platform>-<channel>" or "project-<id>" for a local file')
    name: str
    custom_emotes: dict[str, list[str]] = Field(default_factory=dict, description="category -> emotes / words")
    baseline_lufs: float | None = Field(default=None, description="Typical loudness over this streamer's VODs")
    baseline_chat_rate: float | None = Field(default=None, description="Typical chat messages per second")
    vods: int = 0
    feedback: int = Field(default=0, description="Corrections recorded (few-shot examples for the AI)")


class StreamerProfileUpdate(BaseModel):
    custom_emotes: dict[str, list[str]] | None = None


class AnalysisStep(BaseModel):
    name: str = Field(description="models | transcribe | audio | text | chat | timeline | scoring")
    done: bool


class AnalysisStatus(BaseModel):
    project_id: str
    analysis: ProjectAnalysis | None
    steps: list[AnalysisStep]
    task: TaskInfo | None = None


class CreateFromUrlRequest(BaseModel):
    url: str = Field(min_length=1, max_length=2048)
    quality_id: str = Field(min_length=1)
    name: str | None = Field(default=None, max_length=200)
    auto_analyze: bool = Field(default=False, description="Queue the analysis right after the download")
    fast_mode: bool = Field(default=False, description="Audio + chat first, the video in pieces for the selected clips")


class CreateFromFileRequest(BaseModel):
    path: str = Field(min_length=1)
    auto_analyze: bool = Field(default=False, description="Queue the analysis right after the import")


class ProjectTaskResponse(BaseModel):
    project: Project
    task: TaskInfo


# --- channels and batches ---------------------------------------------------


class ChannelVodsRequest(BaseModel):
    url: str = Field(min_length=1, max_length=2048, description="A channel link (or a bare channel name link)")
    limit: int = Field(default=5, ge=1, le=50)


class ChannelVod(BaseModel):
    url: str
    video_id: str
    title: str
    duration_s: float | None = None
    published_at: float | None = None
    thumbnail_url: str | None = None
    project_id: str | None = Field(default=None, description="Already imported into this project")


class ChannelVods(BaseModel):
    platform: Platform
    channel: str
    url: str = Field(description="The listing that was read")
    vods: list[ChannelVod]


class BatchRequest(BaseModel):
    urls: list[str] = Field(min_length=1, max_length=50)
    auto_analyze: bool = True
    fast_mode: bool | None = Field(default=None, description="null = automatic: on for VODs longer than 30 min")
    max_height: int = Field(default=1080, ge=144, le=4320, description="Best quality up to this height")
    skip_existing: bool = Field(default=True, description="Skip VODs that already have a project")


class BatchItem(BaseModel):
    url: str
    status: Literal["queued", "skipped", "failed"]
    project_id: str | None = None
    task: TaskInfo | None = None
    error_code: str | None = None
    error_message: str | None = None


class BatchResponse(BaseModel):
    items: list[BatchItem]


class ModelInfo(BaseModel):
    id: str = Field(description="whisper-small | whisper-medium | whisper-turbo | yamnet | sentiment")
    kind: str
    approx_bytes: int
    installed: bool


class ToolInfo(BaseModel):
    available: bool
    version: str | None = None
    path: str | None = None


class ToolsStatus(BaseModel):
    ffmpeg: ToolInfo
    ffprobe: ToolInfo
    ytdlp: ToolInfo
    projects_dir: str
    ytdlp_latest: str | None = Field(default=None, description="Newest yt-dlp on PyPI (checked on start when enabled)")
