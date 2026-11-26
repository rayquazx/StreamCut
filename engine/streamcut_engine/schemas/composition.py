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


class SecondSource(BaseModel):
    kind: Literal["facecam", "file"] = "facecam"
    file_path: str | None = None
    region: RelRect | None = Field(default=None, description="Manual webcam region; null = from face detection")


class ClipComposition(BaseModel):
    layout: LayoutKind | None = Field(default=None, description="null = batch default")
    fill: FillMode = FillMode.crop
    crop_mode: CropMode = CropMode.face
    manual_x: float = Field(default=0.5, ge=0, le=1, description="Crop centre for manual mode (relative)")
    split: SplitParams = Field(default_factory=SplitParams)
    pip: PipParams = Field(default_factory=PipParams)
    second: SecondSource = Field(default_factory=SecondSource)
    subtitles: OverlayBox | None = None
    banner: OverlayBox | None = None
    banner_asset: str | None = Field(default=None, description="Override of the batch banner for this clip")


class SafePlatform(str, Enum):
    tiktok = "tiktok"
    reels = "reels"
    shorts = "shorts"


class BatchComposition(BaseModel):
    format: FrameFormat = Field(default_factory=FrameFormat)
    layout: LayoutKind = LayoutKind.clean
    background_id: str = "blur"
    banner_asset: str | None = None
    banner_enabled: bool = True
    subtitles_enabled: bool = True
    subtitle_style: str = "classic"
    safe_platform: SafePlatform = SafePlatform.tiktok
    show_safe_zones: bool = True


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
    source_width: int
    source_height: int
    warnings: list[SafeZoneWarning]
    zones: list[SafeZone]
    zones_approximate: bool


class AssetUpload(BaseModel):
    path: str = Field(min_length=1, description="Local file chosen by the user")
    name: str | None = None
    category: str = "custom"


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
