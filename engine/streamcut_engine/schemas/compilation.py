"""Phase 5: compilations — several clips (any projects) in one longer video with chapters."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

from .library import LibraryClip

CompilationStatus = Literal["queued", "running", "done", "failed", "cancelled"]


class ClipRef(BaseModel):
    project_id: str
    moment_id: str


class CompilationPick(BaseModel):
    """«Build the best»: top clips of the library by score, within a total length."""

    category: str | None = None
    streamer: str | None = None
    date_from: float | None = Field(default=None, description="Epoch seconds (VOD publish date, else project date)")
    date_to: float | None = None
    selected_only: bool = False
    top_n: int = Field(default=10, ge=1, le=50)
    max_total_s: float = Field(default=600, ge=30, le=3600, description="Clips are added while the sum fits")


class CompilationPicked(BaseModel):
    clips: list[LibraryClip]
    total_s: float


class CompilationRequest(BaseModel):
    title: str = Field(min_length=1, max_length=100)
    clips: list[ClipRef] = Field(max_length=100, description="In the order they play")
    format: Literal["auto", "9:16", "16:9", "1:1"] = Field(
        default="auto", description="auto = the frame of the first clip; other frames are fitted on a blurred fill")
    resolution: Literal["1080p", "4k"] = "1080p"
    fps: Literal[30, 60] = 30
    transition: Literal["none", "fade"] = Field(
        default="none", description="none: joined without re-encoding when the clips match; fade: 0.5 s crossfade")
    intro: bool = Field(default=True, description="A 2 s title card before the first clip")
    loudnorm: bool = Field(default=True, description="Each clip normalised to -14 LUFS (as in the export)")


class CompilationClip(BaseModel):
    project_id: str
    moment_id: str
    title: str
    streamer: str | None = None
    category: str = ""
    duration: float = Field(description="Output seconds of the clip (after its cuts)")
    at: float | None = Field(default=None, description="Where the clip starts in the compilation (chapters)")
    status: Literal["queued", "running", "done", "failed", "cancelled"] = "queued"
    progress: float = 0.0


class Compilation(BaseModel):
    id: str
    title: str
    created_at: float
    status: CompilationStatus = "queued"
    task_id: str | None = None
    settings: CompilationRequest
    clips: list[CompilationClip]
    file: str | None = None
    chapters_file: str | None = Field(default=None, description="Chapters for the video description (.chapters.txt)")
    caption_file: str | None = Field(default=None, description="Title, chapters and hashtags (.txt)")
    duration: float | None = None
    size_bytes: int | None = None
    reencoded: bool | None = Field(default=None, description="false: joined without re-encoding (stream copy)")
    seconds: float | None = None
    error: str | None = None
    error_code: str | None = None
