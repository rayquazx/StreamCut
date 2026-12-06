"""Stage 6: export queue."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

JobStatus = Literal["queued", "running", "done", "failed", "cancelled"]


class ExportSettings(BaseModel):
    """Per project (project.json -> export)."""

    preset: Literal["tiktok", "reels", "shorts", "youtube", "custom"] = "tiktok"
    container: Literal["mp4", "mov", "webm"] = "mp4"
    codec: Literal["h264", "hevc", "prores"] = Field(default="h264", description="mp4: h264/hevc, mov: h264/prores, webm: VP9")
    resolution: Literal["1080p", "4k"] = "1080p"
    fps: Literal[30, 60] = 30
    quality: Literal["high", "standard"] = "high"
    loudnorm: bool = Field(default=True, description="Normalise to -14 LUFS, true peak -1 dBTP")
    name_template: str = Field(default="{номер}_{тема}", min_length=1, max_length=120)
    output_dir: str | None = Field(default=None, description="null = <export folder from Settings>/<project>")
    srt: bool = Field(default=False, description="Also write <clip name>.srt next to each clip")


class ExportPreset(BaseModel):
    id: str
    name: str
    container: Literal["mp4", "mov", "webm"]
    codec: Literal["h264", "hevc", "prores"]
    resolution: Literal["1080p", "4k"]
    fps: Literal[30, 60]
    video_kbps: dict[str, int] = Field(default_factory=dict, description="Target video bitrate per resolution")
    max_duration_s: float | None = None
    note: str = ""


class ExportJob(BaseModel):
    moment_id: str
    index: int = Field(description="1-based number in the batch ({номер})")
    title: str
    duration: float = Field(description="Output seconds (after cuts)")
    status: JobStatus = "queued"
    progress: float = 0.0
    eta_s: float | None = None
    file: str | None = Field(default=None, description="Final file path (when done)")
    srt_file: str | None = Field(default=None, description="Subtitles written next to the clip (.srt)")
    size_bytes: int | None = None
    encoder: str | None = Field(default=None, description="Encoder label, e.g. NVENC / CPU")
    fell_back: bool = Field(default=False, description="Hardware encoder failed, re-encoded on the CPU")
    seconds: float | None = Field(default=None, description="Wall time spent on this clip (render + loudness)")
    speed: float | None = Field(default=None, description="Output seconds per wall second (x realtime)")
    loudness_lufs: float | None = None
    error: str | None = None
    error_code: str | None = None
    too_long: bool = Field(default=False, description="Longer than the platform preset allows")


class ExportState(BaseModel):
    project_id: str
    settings: ExportSettings
    output_dir: str
    task_id: str | None = None
    running: bool = False
    paused: bool = False
    interrupted: bool = Field(default=False, description="The app closed during the last export: some clips are unfinished")
    jobs: list[ExportJob]


class StartExportRequest(BaseModel):
    moment_ids: list[str] | None = Field(default=None, description="null = all selected clips in timeline order")


class TaskItem(BaseModel):
    """Per-item progress inside a batch task (export: one per clip)."""

    id: str
    status: JobStatus
    progress: float = 0.0
    eta_s: float | None = None
    detail: str | None = None
