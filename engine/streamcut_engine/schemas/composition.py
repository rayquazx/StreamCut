"""Stage 4: composition models. Overlay coordinates are percentages of the frame."""

from __future__ import annotations

from enum import Enum
from typing import Literal

from pydantic import BaseModel, Field


class FormatPreset(str, Enum):
    vertical = "9:16"
    square = "1:1"
    wide = "16:9"
    custom = "custom"


PRESET_SIZES: dict[str, tuple[int, int]] = {"9:16": (1080, 1920), "1:1": (1080, 1080), "16:9": (1920, 1080)}


class FrameFormat(BaseModel):
    preset: FormatPreset = FormatPreset.vertical
    width: int = Field(default=1080, ge=240, le=4096)
    height: int = Field(default=1920, ge=240, le=4096)


class LayoutKind(str, Enum):
    clean = "clean"
    split = "split"
    pip = "pip"


class FillMode(str, Enum):
    crop = "crop"
    fit = "fit"


class CropMode(str, Enum):
    face = "face"
    center = "center"
    manual = "manual"


class RelRect(BaseModel):
    """Rectangle in relative source coordinates (0..1)."""

    x: float = Field(ge=0, le=1)
    y: float = Field(ge=0, le=1)
    w: float = Field(gt=0, le=1)
    h: float = Field(gt=0, le=1)


class OverlayBox(BaseModel):
    """Overlay in % of the output frame: left/top/width/height (height 0 = keep aspect)."""

    enabled: bool = True
    x: float = Field(ge=-50, le=150)
    y: float = Field(ge=-50, le=150)
    w: float = Field(gt=0, le=100)
    h: float = Field(default=0, ge=0, le=100)


class SplitParams(BaseModel):
    ratio: float = Field(default=0.5, ge=0.2, le=0.8, description="Share of the frame for the top (main) video")
    face_on_top: bool = False


class PipParams(BaseModel):
    corner: Literal["tl", "tr", "bl", "br"] = "br"
    size: float = Field(default=32, ge=10, le=60, description="% of the frame width")
    margin: float = Field(default=4, ge=0, le=20)
    border: bool = Field(default=False, description="White frame around the window")
    rounded: bool = Field(default=False, description="Rounded corners")


class SecondSource(BaseModel):
    kind: Literal["facecam", "file"] = "facecam"
    file_path: str | None = None
    region: RelRect | None = Field(default=None, description="Manual webcam region; null = from face detection")


class ClipComposition(BaseModel):
    layout: LayoutKind | None = Field(default=None, description="null = batch default")
    fill: FillMode | None = Field(default=None, description="null = batch default (BatchComposition.fill)")
    crop_mode: CropMode = CropMode.face
    manual_x: float = Field(default=0.5, ge=0, le=1, description="Crop centre for manual mode (relative)")
    manual_y: float = Field(default=0.5, ge=0, le=1, description="Crop centre for manual mode (relative)")
    zoom: float = Field(default=1.0, ge=1, le=3, description="Manual crop zoom (1 = largest window)")
    fit_y: float = Field(default=0.5, ge=0, le=1, description="Fit: vertical position of the video (0 top, 1 bottom)")
    fit_zoom: float = Field(default=1.0, ge=1, le=1.5, description="Fit: enlarge the video, cutting its edges")
    sharpen: bool = Field(default=False, description="Light unsharp after upscaling (crop)")
    split: SplitParams = Field(default_factory=SplitParams)
    pip: PipParams = Field(default_factory=PipParams)
    second: SecondSource = Field(default_factory=SecondSource)
    subtitles: OverlayBox | None = None
    banner: OverlayBox | None = None
    banner_asset: str | None = Field(default=None, description="Override of the batch banner for this clip")
    banner_off: bool = Field(default=False, description="No banner in this clip, even when the batch has one (removed for this clip)")
    hook: OverlayBox | None = Field(default=None, description="Hook title box (text width and position)")
    watermark: OverlayBox | None = Field(default=None, description="Watermark / logo box (height 0 = keep aspect)")


class ProgressBar(BaseModel):
    """A thin bar that fills from left to right over the clip (drawn in the ASS, so preview == export)."""

    enabled: bool = False
    color: str = Field(default="#EC4899", pattern=r"^#[0-9A-Fa-f]{6}$")
    height: float = Field(default=0.8, ge=0.2, le=3, description="% of the frame height")
    position: Literal["top", "bottom"] = "bottom"


class SafePlatform(str, Enum):
    tiktok = "tiktok"
    reels = "reels"
    shorts = "shorts"


class BatchComposition(BaseModel):
    format: FrameFormat = Field(default_factory=FrameFormat)
    layout: LayoutKind = LayoutKind.clean
    fill: FillMode = Field(default=FillMode.fit, description="Default fill of the clips: fit = the whole frame over a background")
    background_id: str = "blur"
    background_color: str = Field(default="#000000", pattern=r"^#[0-9A-Fa-f]{6}$", description="Background 'color' (own colour)")
    bg_blur: int = Field(default=50, ge=0, le=100, description="Blurred background strength (50 ~ boxblur=20:2 at full size)")
    bg_dim: int = Field(default=15, ge=0, le=60, description="Blurred background darkening, % (15 = eq=brightness=-0.15)")
    banner_asset: str | None = None
    banner_enabled: bool = True
    subtitles_enabled: bool = True
    subtitle_style: str = "classic"
    safe_platform: SafePlatform = SafePlatform.tiktok
    show_safe_zones: bool = True
    hook_enabled: bool = Field(default=False, description="Hook title (the moment's title) over the first seconds")
    hook_duration: float = Field(default=3.0, ge=1, le=10, description="Seconds the hook title stays on screen")
    progress: ProgressBar = Field(default_factory=ProgressBar)
    watermark_asset: str | None = Field(default=None, description="PNG in <project>/assets/ shown in every clip")
    watermark_opacity: float = Field(default=0.7, ge=0.1, le=1)


class CropPoint(BaseModel):
    t: float = Field(description="Seconds from the clip start")
    cx: float
    cy: float


class CropTrack(BaseModel):
    source: Literal["face", "center"]
    confidence: float | None = Field(default=None, description="Median detector score of the followed face")
    face: RelRect | None = Field(default=None, description="Typical face box (relative source coords)")
    facecam: RelRect | None = Field(default=None, description="Webcam region derived from the face")
    points: list[CropPoint]
    keyframes: int = 0
    frames_with_face: int = 0


class SafeZone(BaseModel):
    side: Literal["top", "bottom", "right"]
    px: int = Field(description="Zone size in output pixels")


class SafeZoneWarning(BaseModel):
    overlay: Literal["subtitles", "banner"]
    side: Literal["top", "bottom", "right"]
    platform: SafePlatform


class Background(BaseModel):
    id: str
    name: str
    category: str
    kind: Literal["blur", "lavfi", "color", "image", "video"]
    builtin: bool = True


class PxRect(BaseModel):
    """Rectangle in output pixels."""

    x: int
    y: int
    w: int
    h: int


class WindowPoint(BaseModel):
    t: float = Field(description="Seconds from the clip start")
    x: float = Field(description="Left edge, relative to the source width")
    y: float = Field(description="Top edge, relative to the source height")


class ViewGeometryPart(BaseModel):
    """One source region and where it lands in the output frame (computed by the engine)."""

    kind: Literal["crop", "fit"]
    box: PxRect = Field(description="Area of the output frame for this view")
    fg: PxRect = Field(description="Where the source region is drawn (fit: smaller than box)")
    window_w: float = Field(description="Source region width, relative")
    window_h: float = Field(description="Source region height, relative")
    points: list[WindowPoint] = Field(description="Region position over time (one point when static)")
    upscale: float = Field(description="Output px per source px")


class ViewGeometry(BaseModel):
    """The engine's geometry for the clip: the UI draws face boxes, the source-frame rectangle and
    turns drags into settings with it instead of re-computing crops."""

    source_width: int = Field(description="Display width of the source (SAR and rotation applied)")
    source_height: int
    main: ViewGeometryPart
    face: ViewGeometryPart | None = None


class CompositionNotice(BaseModel):
    code: Literal["upscale", "no_facecam"]
    params: dict[str, float] = Field(default_factory=dict)


class ClipCompositionView(BaseModel):
    """Everything the composition screen needs for one clip."""

    moment_id: str
    start: float
    end: float
    batch: BatchComposition
    clip: ClipComposition
    layout: LayoutKind = Field(description="Effective layout (clip override or batch default)")
    frame: FrameFormat
    crop: CropTrack | None = None
    source_width: int = Field(description="Display width of the source (SAR and rotation applied)")
    source_height: int
    geometry: ViewGeometry | None = None
    notices: list[CompositionNotice] = Field(default_factory=list)
    warnings: list[SafeZoneWarning]
    zones: list[SafeZone]
    zones_approximate: bool
    auto_overlays: list[str] = Field(default_factory=list,
                                     description="Overlays placed automatically (fit: in the background bands, inside safe zones)")
    fill_from_batch: bool = Field(default=True, description="clip.fill is the batch default (the clip has none of its own)")


class AssetUpload(BaseModel):
    path: str = Field(min_length=1, description="Local file chosen by the user")
    name: str | None = None
    category: str = "custom"


class ClipBannerState(BaseModel):
    banner_asset: str | None = None
    banner_off: bool = False


class BannerSnapshot(BaseModel):
    """Banner state before a removal: sent back to restore it (Ctrl+Z)."""

    batch_asset: str | None = None
    clips: dict[str, ClipBannerState] = Field(default_factory=dict)


class BannerRemoval(BaseModel):
    view: "ClipCompositionView"
    undo: BannerSnapshot
    unused_files: list[str] = Field(description="Banner files no clip uses any more: they stay in the banner library")


class LibraryBanner(BaseModel):
    """A banner file of the project (<project>/assets/)."""

    asset: str
    width: int
    height: int
    has_alpha: bool
    uses: int = Field(description="How many references (clips + the batch) use it; 0 = can be deleted from the library")


class BannerInfo(BaseModel):
    asset: str
    width: int
    height: int
    has_alpha: bool
    warning: str | None = Field(default=None, description="e.g. no_alpha")


class SafeZonesConfig(BaseModel):
    reference_width: int
    reference_height: int
    platforms: dict[str, dict[str, int | str]]
