"""Stage 6: export queue."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field, model_validator

JobStatus = Literal["queued", "running", "done", "failed", "cancelled"]


class ExportSettings(BaseModel):
    """Per project (project.json -> export)."""

    preset: Literal["tiktok", "reels", "shorts", "youtube", "custom"] = "tiktok"
    container: Literal["mp4", "mov", "webm"] = "mp4"
    codec: Literal["h264", "hevc", "prores"] = Field(default="h264", description="mp4: h264/hevc, mov: h264/prores, webm: VP9")
    resolution: Literal["1080p", "4k"] = "1080p"
    fps: Literal[0, 30, 60] = Field(default=30, description="0 = as the source (60 for a 50+ fps source, else 30)")
    quality: Literal["high", "standard"] = "high"
    loudnorm: bool = Field(default=True, description="Normalise to -14 LUFS, true peak -1 dBTP")
    name_template: str = Field(default="{номер}_{тема}", min_length=1, max_length=120)
    output_dir: str | None = Field(default=None, description="null = <export folder from Settings>/<project>")
    srt: bool = Field(default=False, description="Also write <clip name>.srt next to each clip")
    captions: bool = Field(default=True, description="Also write <clip name>.txt: title, caption and hashtags for the platform")
    targets: list[Literal["tiktok", "reels", "shorts", "youtube"]] = Field(
        default_factory=list,
        description="Two or more platforms: every clip is rendered with each preset into <folder>/<platform>/; "
                    "fewer = one export with the settings above",
    )


class ExportPreset(BaseModel):
    id: str
    name: str
    container: Literal["mp4", "mov", "webm"]
    codec: Literal["h264", "hevc", "prores"]
    resolution: Literal["1080p", "4k"]
    fps: Literal[30, 60]
    video_kbps: dict[str, int] = Field(default_factory=dict, description="Target video bitrate per resolution")
    max_duration_s: float | None = None
    safe_platform: str | None = Field(default=None, description="Safe zones of this platform (Composition follows the preset)")
    note: str = ""


def job_key(moment_id: str, target: str | None) -> str:
    """One queue entry per clip, or per clip x platform when exporting to several at once."""
    return f"{moment_id}@{target}" if target else moment_id


class ExportJob(BaseModel):
    moment_id: str
    target: str | None = Field(default=None, description="Platform preset of this file (several platforms at once)")
    key: str = Field(default="", description="Queue id: moment id, or <moment>@<platform>")
    index: int = Field(description="1-based number in the batch ({номер})")
    title: str
    duration: float = Field(description="Output seconds (after cuts)")
    status: JobStatus = "queued"
    progress: float = 0.0
    eta_s: float | None = None
    file: str | None = Field(default=None, description="Final file path (when done)")
    srt_file: str | None = Field(default=None, description="Subtitles written next to the clip (.srt)")
    caption_file: str | None = Field(default=None, description="Title / caption / hashtags next to the clip (.txt)")
    size_bytes: int | None = None
    encoder: str | None = Field(default=None, description="Encoder label, e.g. NVENC / CPU")
    fell_back: bool = Field(default=False, description="Hardware encoder failed, re-encoded on the CPU")
    seconds: float | None = Field(default=None, description="Wall time spent on this clip (render + loudness)")
    speed: float | None = Field(default=None, description="Output seconds per wall second (x realtime)")
    loudness_lufs: float | None = None
    error: str | None = None
    error_code: str | None = None
    too_long: bool = Field(default=False, description="Longer than the platform preset allows")
    max_duration_s: float | None = Field(default=None, description="The platform's limit (for «trim to the limit»)")

    @model_validator(mode="after")
    def _fill_key(self) -> ExportJob:
        if not self.key:
            self.key = job_key(self.moment_id, self.target)
        return self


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


class ApprovedProject(BaseModel):
    """One project in «export all approved»: its selected clips and what still needs rendering."""

    project_id: str
    name: str
    clips: int = Field(description="Selected clips")
    pending: int = Field(description="Files not exported yet with the current settings")
    status: Literal["pending", "done", "running", "started", "failed"]
    task_id: str | None = None
    error_code: str | None = None


class ApprovedSummary(BaseModel):
    projects: list[ApprovedProject]
    clips: int
    pending: int


class ExportAllRequest(BaseModel):
    targets: list[Literal["tiktok", "reels", "shorts", "youtube"]] | None = Field(
        default=None, description="Set these platforms in every project first (null = keep each project's settings)"
    )


class FitRequest(BaseModel):
    max_s: float = Field(gt=1, description="Output length limit, seconds")
