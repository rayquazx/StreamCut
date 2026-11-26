from typing import Annotated, Literal

from pydantic import BaseModel, Field

Percent = Annotated[float, Field(ge=0, le=100)]
Dimension = Annotated[int, Field(ge=64, le=8192)]
Platform = Literal["tiktok", "reels", "shorts"]
AssetKind = Literal["banner", "background", "video"]


class Point(BaseModel):
    x: Percent
    y: Percent


class ClipComposition(BaseModel):
    layout: Literal["clean", "split", "pip"] = "clean"
    ratio: float = Field(default=0.65, ge=0.2, le=0.8)
    corner: Literal["tl", "tr", "bl", "br"] = "tr"
    pip_size: float = Field(default=0.3, ge=0.15, le=0.6)
    second_id: str | None = None
    background: str = "black"
    banner_id: str | None = None
    banner: Point = Field(default_factory=lambda: Point(x=5, y=5))
    subtitle: Point = Field(default_factory=lambda: Point(x=15, y=70))
    show_banner: bool = True
    show_subtitle: bool = True
    show_zones: bool = True
    platform: Platform = "tiktok"


class FrameSize(BaseModel):
    width: Dimension = 1080
    height: Dimension = 1920


class Composition(BaseModel):
    frame: FrameSize = Field(default_factory=FrameSize)
    default_banner_id: str | None = None
    clips: dict[str, ClipComposition] = Field(default_factory=dict)


class CompositionPatch(BaseModel):
    frame: FrameSize | None = None
    default_banner_id: str | None = None
    clips: dict[str, ClipComposition] = Field(default_factory=dict)


class AssetImport(BaseModel):
    path: str
    kind: AssetKind


class CompositionAsset(BaseModel):
    id: str
    name: str
    kind: AssetKind
    width: int
    height: int


class PreviewRequest(BaseModel):
    moment_id: str
    time: float = Field(ge=0)
    frame: FrameSize
    clip: ClipComposition
    banner_id: str | None = None


class Rect(Point):
    width: Percent
    height: Percent


class Face(Rect):
    confidence: float


class CompositionPreview(BaseModel):
    image: str
    source_crop: Rect
    second_crop: Rect | None
    subtitle: Rect
    face: Face | None
    caption: str
    zones: list[Rect]
    banner: Rect | None
    warning: bool
