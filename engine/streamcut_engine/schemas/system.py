"""Stage 6: app settings, system metrics, encoders."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

EncoderPref = Literal["auto", "nvenc", "amf", "qsv", "videotoolbox", "cpu"]


class AppSettings(BaseModel):
    """Engine-wide preferences, kept in <data dir>/settings.json; applied without a restart."""

    language: Literal["ru", "en"] = "ru"
    whisper_model: Literal["small", "medium"] = "small"
    projects_dir: str | None = Field(default=None, description="null = ~/Videos/StreamCut/проекты")
    export_dir: str | None = Field(default=None, description="null = ~/Videos/StreamCut/клипы")
    encoder: EncoderPref = "auto"
    cpu_limit: int = Field(default=100, ge=10, le=100, description="% of logical cores used for processing threads")
    ram_limit_gb: float | None = Field(default=None, ge=1, le=512, description="Soft limit for the engine + ffmpeg; null = none")
    priority: Literal["normal", "low"] = "normal"
    parallel_exports: int = Field(default=1, ge=1, le=3)
    check_updates: bool = True


class SettingsView(BaseModel):
    settings: AppSettings
    projects_dir: str = Field(description="Effective projects folder")
    export_dir: str = Field(description="Effective export folder")
    cpu_count: int
    ram_total_gb: float
    threads: int = Field(description="Processing threads allowed by the CPU limit")


class DiskInfo(BaseModel):
    path: str
    free_bytes: int
    total_bytes: int


class GpuInfo(BaseModel):
    name: str
    util_percent: float | None = None
    mem_used_bytes: int | None = None
    mem_total_bytes: int | None = None


class ProcessUsage(BaseModel):
    pid: int
    name: str
    label: str = Field(description="What it does, e.g. export / analysis / engine / app")
    cpu_percent: float = Field(description="% of the whole machine")
    rss_bytes: int


class SystemSnapshot(BaseModel):
    cpu_percent: float
    ram_used_bytes: int
    ram_total_bytes: int
    disks: list[DiskInfo]
    gpu: GpuInfo | None = None
    processes: list[ProcessUsage] = Field(description="StreamCut processes (engine, ffmpeg, app), heaviest first")
    app_cpu_percent: float = Field(description="All StreamCut processes together, % of the machine")
    app_rss_bytes: int
    paused: bool
    waiting_for_memory: bool = False


class EncoderInfo(BaseModel):
    id: str = Field(description="ffmpeg encoder name, e.g. h264_nvenc")
    kind: Literal["nvenc", "amf", "qsv", "videotoolbox", "cpu"]
    codec: Literal["h264", "hevc", "prores", "vp9"]
    label: str
    available: bool


class PauseState(BaseModel):
    paused: bool
