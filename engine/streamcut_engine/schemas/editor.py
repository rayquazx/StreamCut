"""Stage 5: subtitles and the clip editor. Times are absolute seconds of the source video."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

from .composition import FrameFormat, OverlayBox, SafeZone, SafeZoneWarning

Animation = Literal["none", "karaoke", "highlight", "pop", "word", "bounce"]


class SubWord(BaseModel):
    w: str = Field(min_length=1)
    s: float
    e: float
    accent: bool = False


class Cue(BaseModel):
    """One subtitle phrase (2-4 words on screen)."""

    id: str
    start: float
    end: float
    words: list[SubWord]
    emoji: str | None = Field(default=None, description="Emoji over the phrase; null = automatic, empty = none")


class EmojiInfo(BaseModel):
    emoji: str
    file: str = Field(description="PNG in the bundled emoji set (GET /emoji/{file})")


class EmojiEvent(BaseModel):
    """An emoji shown over a phrase, in output time; position and size in % of the frame."""

    start: float
    end: float
    emoji: str
    file: str
    x: float = Field(description="Centre, % of the frame width")
    y: float = Field(description="Centre, % of the frame height")
    size: float = Field(description="Height, % of the frame height")


class TimeRange(BaseModel):
    start: float
    end: float


class ClipTracks(BaseModel):
    """Editor timeline tracks for a source range (seconds of the source video)."""

    start: float
    end: float
    wave_per_s: int = Field(description="Waveform buckets per second")
    waveform: list[float] = Field(description="Peak level per bucket, 0..1 (loudest in the range = 1)")
    chat: list[float] | None = Field(description="Chat speed per second relative to the VOD's usual speed; null = no chat")
    words: list[TimeRange] = Field(description="Transcribed word boundaries, for snapping the trim handles")


class SubtitleStyle(BaseModel):
    id: str
    name: str
    font: str = Field(description="Font family / full name as libass sees it")
    bold: bool = False
    size: float = Field(default=6.0, ge=2, le=20, description="% of the frame height")
    color: str = "#FFFFFF"
    accent_color: str = "#FACC15"
    outline_color: str = "#000000"
    outline: float = Field(default=0, ge=0, le=20, description="% of the font size")
    shadow: float = Field(default=0, ge=0, le=20, description="% of the font size")
    shadow_color: str = "#000000"
    box: bool = Field(default=False, description="Opaque box behind the text")
    box_color: str = "#000000"
    glow: float = Field(default=0, ge=0, le=20, description="Blur of the outline (neon)")
    uppercase: bool = False
    italic: bool = False
    animation: Animation = "none"
    words_per_line: int = Field(default=3, ge=2, le=5, description="Words per line")
    max_lines: int = Field(default=1, ge=1, le=2, description="Lines per phrase (a long phrase wraps onto a second line)")
    user: bool = Field(default=False, description="Saved by the user (subtitle_presets.json)")


class StyleOverrides(BaseModel):
    """User tweaks on top of the chosen style (null = keep the style's value)."""

    font: str | None = None
    bold: bool | None = None
    size: float | None = Field(default=None, ge=2, le=20)
    color: str | None = None
    accent_color: str | None = None
    outline: float | None = Field(default=None, ge=0, le=20)
    outline_color: str | None = None
    shadow: float | None = Field(default=None, ge=0, le=20)
    shadow_color: str | None = None
    uppercase: bool | None = None
    animation: Animation | None = None
    words_per_line: int | None = Field(default=None, ge=2, le=5)
    max_lines: int | None = Field(default=None, ge=1, le=2)


class SubtitlePresetCreate(BaseModel):
    """Save the current look (a style + overrides) as the user's own preset."""

    name: str = Field(min_length=1, max_length=40)
    base: str = Field(description="Style id the overrides apply to")
    overrides: StyleOverrides = Field(default_factory=StyleOverrides)


class ClipMusic(BaseModel):
    """Background music of a clip: the user's own file, ducked under speech."""

    asset: str = Field(min_length=1, description="File name in <project>/assets (music-*)")
    volume: float = Field(default=0.25, ge=0, le=1, description="Music level when nobody speaks (linear)")
    duck_db: float = Field(default=-12, ge=-40, le=0, description="Extra attenuation while speech is heard")
    offset: float = Field(default=0, ge=0, description="Start position in the music file, s")


class GainPoint(BaseModel):
    t: float = Field(description="Output seconds")
    g: float = Field(description="Music gain relative to its volume, 0..1")


class MusicInfo(BaseModel):
    asset: str
    duration: float


class ClipEdit(BaseModel):
    """Editor changes of one clip, kept in project.json -> clip_edits[moment_id]."""

    cues: list[Cue] | None = Field(default=None, description="Edited phrases; null = built from the transcript")
    style_id: str | None = Field(default=None, description="null = batch default style")
    style: StyleOverrides = Field(default_factory=StyleOverrides)
    cuts: list[TimeRange] = Field(default_factory=list, description="Removed parts (source seconds)")
    banner_range: TimeRange | None = Field(default=None, description="Banner visibility (source seconds); null = whole clip")
    hook_text: str | None = Field(default=None, max_length=120, description="Hook title; null = the moment's title")
    music: ClipMusic | None = Field(default=None, description="Background music; null = none")
    emoji_auto: bool = Field(default=False, description="Emoji over phrases by their meaning (config/emoji.yaml)")


class ProxyState(BaseModel):
    key: str
    ready: bool
    task_id: str | None = None


class ClipEditView(BaseModel):
    """Everything the editor needs for one clip."""

    moment_id: str
    start: float = Field(description="Clip bounds in source seconds (trim)")
    end: float
    auto_start: float
    auto_end: float
    duration: float = Field(description="Output duration after cuts")
    segments: list[TimeRange] = Field(description="Kept parts in source seconds")
    edit: ClipEdit
    cues: list[Cue] = Field(description="Effective phrases")
    style: SubtitleStyle = Field(description="Effective style (with overrides)")
    frame: FrameFormat
    subtitles: OverlayBox | None
    banner: OverlayBox | None
    banner_url_name: str | None = Field(default=None, description="Banner asset file name, if any")
    warnings: list[SafeZoneWarning]
    zones: list[SafeZone]
    proxy: ProxyState
    has_transcript: bool
    hook_enabled: bool = Field(default=False, description="The batch shows a hook title (Composition)")
    hook_title: str = Field(default="", description="Default hook text: the moment's title")
    watermark_url_name: str | None = Field(default=None, description="Watermark asset file name, if any")
    watermark: OverlayBox | None = None
    watermark_opacity: float = 1.0
    music_envelope: list[GainPoint] = Field(default_factory=list,
                                            description="Ducking envelope (piecewise linear), same as the export")
    music_length: float | None = Field(default=None, description="Music file duration, s (it loops)")
    emoji_events: list[EmojiEvent] = Field(default_factory=list, description="Same emoji the export burns in")


class ClipEditPut(BaseModel):
    """Save editor changes; start/end update the moment bounds (same as on the Moments screen)."""

    edit: ClipEdit
    start: float | None = None
    end: float | None = None


class FontInfo(BaseModel):
    name: str = Field(description="Name used in ASS (lowercase for JASSUB lookup)")
    file: str
