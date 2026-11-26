"""Source stage models: link probing, local media info, projects."""

from __future__ import annotations

from enum import Enum

from pydantic import BaseModel, Field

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


class ProjectPaths(BaseModel):
    """Relative to the project folder when inside it, absolute otherwise."""

    video: str | None = None
    audio: str | None = None
    chat: str | None = None
    poster: str | None = None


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


class ProjectAnalysis(BaseModel):
    status: AnalysisState
    model: WhisperModelName = WhisperModelName.small
    language: str | None = None
    task_id: str | None = None
    started_at: float | None = None
    finished_at: float | None = None
    error: ProjectError | None = None
    timings: dict[str, float] = Field(default_factory=dict, description="Seconds spent per step in the last run")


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
    error: ProjectError | None = None
    task_id: str | None = None
    analysis: ProjectAnalysis | None = None


class StartAnalysisRequest(BaseModel):
    model: WhisperModelName | None = Field(default=None, description="Default: engine config (small)")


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


class CreateFromFileRequest(BaseModel):
    path: str = Field(min_length=1)


class ProjectTaskResponse(BaseModel):
    project: Project
    task: TaskInfo


class ToolInfo(BaseModel):
    available: bool
    version: str | None = None
    path: str | None = None


class ToolsStatus(BaseModel):
    ffmpeg: ToolInfo
    ffprobe: ToolInfo
    ytdlp: ToolInfo
    projects_dir: str
