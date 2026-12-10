"""API contract models. Every change here must be followed by `npm run contract`
(regenerates shared/openapi.json and shared/src/api.gen.ts)."""

from typing import Annotated, Literal, Union

from pydantic import BaseModel, Field

from .composition import (
    AssetUpload,
    Background,
    BannerInfo,
    BannerRemoval,
    BannerSnapshot,
    BatchComposition,
    ProgressBar,
    ClipComposition,
    ClipBannerState,
    ClipCompositionView,
    CompositionNotice,
    CropMode,
    CropPoint,
    CropTrack,
    FillMode,
    FormatPreset,
    FrameFormat,
    LayoutKind,
    LibraryBanner,
    OverlayBox,
    PipParams,
    PxRect,
    RelRect,
    SafePlatform,
    SafeZone,
    SafeZoneWarning,
    SafeZonesConfig,
    SecondSource,
    SplitParams,
    ViewGeometry,
    ViewGeometryPart,
    WindowPoint,
    PRESET_SIZES,
)
from .editor import (
    Animation,
    ClipEdit,
    ClipMusic,
    EmojiEvent,
    EmojiInfo,
    GainPoint,
    MusicInfo,
    ClipEditPut,
    ClipEditView,
    ClipTracks,
    Cue,
    FontInfo,
    ProxyState,
    StyleOverrides,
    SubtitlePresetCreate,
    SubWord,
    SubtitleStyle,
    TimeRange,
)
from .templates import LookTemplate, TemplateApplied, TemplateApply, TemplateCreate, TemplateUndo
from .posts import ClipPosts, PostDraft, PostLimits, PostPut, PostsGenerate
from .export import (
    ApprovedProject,
    ApprovedSummary,
    ExportAllRequest,
    ExportJob,
    ExportPreset,
    FitRequest,
    ExportSettings,
    ExportState,
    JobStatus,
    StartExportRequest,
)
from .system import (
    CacheInfo,
    GpuAdapter,
    GpuPref,
    GpuView,
    AiDeviceStatus,
    LlmCheckResult,
    LlmStatus,
    OllamaStatus,
    MoveRequest,
    SecretsStatus,
    SecretsUpdate,
    UpdateInfo,
    AppSettings,
    DiskInfo,
    EncoderInfo,
    EncoderPref,
    GpuInfo,
    PauseState,
    ProcessUsage,
    SettingsView,
    SystemSnapshot,
)
from .library import LibraryClip, LibraryFacet, LibraryPage, LibraryQuery
from .watch import (
    WatchCheckResult,
    WatchedChannel,
    WatchedChannelCreate,
    WatchedChannelPatch,
    WatchView,
    WsWatch,
)
from .source import (
    ModelInfo,
    Moment,
    MomentCategory,
    MomentEdit,
    MomentPatch,
    MomentReason,
    MomentsResponse,
    RescoreRequest,
    AnalysisState,
    AnalysisStatus,
    AnalysisStep,
    AnalysisPerf,
    ProjectAnalysis,
    StepPerf,
    StartAnalysisRequest,
    StreamerProfile,
    LabelsExportResult,
    LabelsExportRequest,
    ManualMomentCreate,
    MomentMergeRequest,
    ManualMoment,
    StreamerProfileUpdate,
    WhisperModelName,
    CreateFromFileRequest,
    CreateFromUrlRequest,
    LinkInfo,
    LinkKind,
    MediaInfo,
    Platform,
    ProbeLinkRequest,
    Project,
    ProjectError,
    ProjectMetadata,
    ProjectPaths,
    VideoSection,
    ProjectSource,
    ProjectStatus,
    ProjectTaskResponse,
    ChannelVodsRequest,
    ChannelVod,
    ChannelVods,
    BatchRequest,
    BatchItem,
    BatchResponse,
    QualityOption,
    SourceKind,
    ToolInfo,
    ToolsStatus,
)
from .tasks import TaskInfo, TaskStatus, TaskTransfer


class HealthResponse(BaseModel):
    status: Literal["ok"] = "ok"
    version: str
    pid: int


class DemoTaskRequest(BaseModel):
    """Synthetic task used to verify the progress/cancel pipeline end to end."""

    duration_s: float = Field(default=5.0, gt=0, le=600)
    steps: int = Field(default=20, ge=1, le=1000)


class ErrorResponse(BaseModel):
    code: str
    message: str
    params: dict[str, str | int | float] = Field(
        default_factory=dict, description="Values for the i18n message, e.g. need_bytes"
    )


# --- WebSocket server -> client messages -----------------------------------


class WsHello(BaseModel):
    type: Literal["hello"] = "hello"
    version: str
    tasks: list[TaskInfo]


class WsTaskUpdate(BaseModel):
    type: Literal["task"] = "task"
    task: TaskInfo


class WsSystem(BaseModel):
    """Live CPU/RAM/GPU/disk snapshot, pushed every couple of seconds."""

    type: Literal["system"] = "system"
    system: SystemSnapshot


WsServerMessage = Annotated[Union[WsHello, WsTaskUpdate, WsSystem, WsWatch], Field(discriminator="type")]

# Models that are not used by any REST route but belong to the contract.
WS_MODELS: list[type[BaseModel]] = [WsHello, WsTaskUpdate, WsSystem, WsWatch]

__all__ = [
    "CacheInfo",
    "GpuAdapter",
    "GpuPref",
    "GpuView",
    "MoveRequest",
    "UpdateInfo",
    "ApprovedProject",
    "ApprovedSummary",
    "ExportAllRequest",
    "ExportJob",
    "ClipPosts",
    "LookTemplate",
    "TemplateApplied",
    "TemplateApply",
    "TemplateCreate",
    "TemplateUndo",
    "PostDraft",
    "PostLimits",
    "PostPut",
    "PostsGenerate",
    "ExportPreset",
    "FitRequest",
    "ExportSettings",
    "ExportState",
    "JobStatus",
    "StartExportRequest",
    "AppSettings",
    "DiskInfo",
    "EncoderInfo",
    "EncoderPref",
    "GpuInfo",
    "PauseState",
    "ProcessUsage",
    "SettingsView",
    "SystemSnapshot",
    "AiDeviceStatus",
    "LlmCheckResult",
    "LlmStatus",
    "OllamaStatus",
    "SecretsStatus",
    "SecretsUpdate",
    "Animation",
    "ClipEdit",
    "ClipMusic",
    "EmojiEvent",
    "EmojiInfo",
    "GainPoint",
    "MusicInfo",
    "ClipEditPut",
    "ClipEditView",
    "ClipTracks",
    "Cue",
    "FontInfo",
    "ProxyState",
    "StyleOverrides",
    "SubtitlePresetCreate",
    "SubWord",
    "SubtitleStyle",
    "TimeRange",
    "AssetUpload",
    "Background",
    "BannerInfo",
    "BannerRemoval",
    "BannerSnapshot",
    "BatchComposition",
    "ProgressBar",
    "ClipComposition",
    "ClipBannerState",
    "ClipCompositionView",
    "CompositionNotice",
    "CropMode",
    "CropPoint",
    "CropTrack",
    "FillMode",
    "FormatPreset",
    "FrameFormat",
    "LayoutKind",
    "LibraryBanner",
    "OverlayBox",
    "PipParams",
    "PxRect",
    "RelRect",
    "SafePlatform",
    "SafeZone",
    "SafeZoneWarning",
    "SafeZonesConfig",
    "SecondSource",
    "SplitParams",
    "ViewGeometry",
    "ViewGeometryPart",
    "WindowPoint",
    "PRESET_SIZES",
    "ModelInfo",
    "Moment",
    "MomentCategory",
    "MomentEdit",
    "MomentPatch",
    "MomentReason",
    "MomentsResponse",
    "RescoreRequest",
    "AnalysisState",
    "AnalysisStatus",
    "AnalysisStep",
    "AnalysisPerf",
    "ProjectAnalysis",
    "StepPerf",
    "StartAnalysisRequest",
    "StreamerProfile",
    "LabelsExportResult",
    "LabelsExportRequest",
    "ManualMomentCreate",
    "MomentMergeRequest",
    "ManualMoment",
    "StreamerProfileUpdate",
    "WhisperModelName",
    "CreateFromFileRequest",
    "CreateFromUrlRequest",
    "DemoTaskRequest",
    "ErrorResponse",
    "HealthResponse",
    "LinkInfo",
    "LinkKind",
    "MediaInfo",
    "Platform",
    "ProbeLinkRequest",
    "Project",
    "ProjectError",
    "ProjectMetadata",
    "ProjectPaths",
    "VideoSection",
    "ProjectSource",
    "ProjectStatus",
    "ProjectTaskResponse",
    "ChannelVodsRequest",
    "ChannelVod",
    "ChannelVods",
    "BatchRequest",
    "BatchItem",
    "BatchResponse",
    "QualityOption",
    "SourceKind",
    "TaskInfo",
    "TaskStatus",
    "TaskTransfer",
    "ToolInfo",
    "ToolsStatus",
    "WS_MODELS",
    "WsHello",
    "WsServerMessage",
    "WsTaskUpdate",
    "WsSystem",
    "WsWatch",
    "LibraryClip",
    "LibraryFacet",
    "LibraryPage",
    "LibraryQuery",
    "WatchCheckResult",
    "WatchedChannel",
    "WatchedChannelCreate",
    "WatchedChannelPatch",
    "WatchView",
]
