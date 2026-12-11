"""Stage 6: app settings, system metrics, encoders."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

EncoderPref = Literal["auto", "nvenc", "amf", "qsv", "videotoolbox", "cpu"]
GpuPref = Literal["auto", "integrated", "discrete"]


class AppSettings(BaseModel):
    """Engine-wide preferences, kept in <data dir>/settings.json; applied without a restart."""

    language: Literal["ru", "en"] = "ru"
    speech_language: Literal["auto", "ru", "en"] = Field(default="auto", description="Speech / subtitle language; auto = detect")
    whisper_model: Literal["small", "medium", "turbo"] = "small"
    projects_dir: str | None = Field(default=None, description="null = ~/Videos/StreamCut/проекты (macOS: ~/Movies)")
    cache_dir: str | None = Field(default=None, description="Previews / proxies / thumbnails; null = inside each project")
    export_dir: str | None = Field(default=None, description="null = ~/Videos/StreamCut/клипы")
    encoder: EncoderPref = "auto"
    gpu: GpuPref = Field(default="auto", description="Which GPU encodes when encoder = auto (laptops with two GPUs)")
    cpu_limit: int = Field(default=100, ge=10, le=100, description="% of logical cores used for processing threads")
    ram_limit_gb: float | None = Field(default=None, ge=1, le=512, description="Soft limit for the engine + ffmpeg; null = none")
    priority: Literal["normal", "low"] = "normal"
    parallel_exports: int = Field(default=1, ge=1, le=3)
    max_parallel_downloads: int = Field(default=2, ge=1, le=3, description="Job queue: downloads / imports at once")
    max_parallel_analyses: int = Field(default=1, ge=1, le=2, description="Job queue: analyses (Whisper) at once")
    check_updates: bool = True
    update_channel: Literal["stable", "beta"] = "beta"
    background_render: bool = Field(default=True, description="Keep exporting in the tray when the window is closed")
    close_to_tray: bool = Field(
        default=False, description="Closing the window hides it in the tray (the channel watcher keeps checking)")
    watch_interval_min: int = Field(default=60, ge=15, le=360, description="How often watched channels are checked")
    ai_device: Literal["auto", "cpu", "cuda"] = Field(
        default="auto", description="Whisper on the NVIDIA GPU (needs the CUDA libraries, downloaded on demand) or the CPU")
    llm_provider: Literal["auto", "off", "ollama", "openai_compatible", "anthropic"] = Field(
        default="auto",
        description="Moment classifier: auto = local Ollama when it runs and has the model, otherwise rules only; "
                    "openai_compatible / anthropic use the user's own key (stored by the app, not here)")
    ollama_url: str = Field(default="http://127.0.0.1:11434", max_length=300)
    ollama_model: str = Field(default="qwen2.5:7b-instruct", max_length=120)
    llm_base_url: str | None = Field(default=None, max_length=300, description="null = the provider's default URL")
    llm_model: str | None = Field(default=None, max_length=120)
    setup_completed: bool = Field(
        default=False, description="First-run wizard done or skipped; a settings.json without the key counts as done")


class AiDeviceStatus(BaseModel):
    supported: bool = Field(description="CUDA for Whisper is offered on this OS (Windows)")
    cuda_devices: int = Field(description="NVIDIA GPUs visible to CTranslate2")
    runtime_installed: bool = Field(description="cuBLAS downloaded (catalog model cuda-runtime)")
    runtime_bytes: int = Field(description="Download size of the CUDA libraries")
    last_device: Literal["cuda", "cpu"] | None = Field(default=None, description="What the last Whisper load used")
    last_error: str | None = Field(default=None, description="Why it fell back to the CPU")


class SecretsUpdate(BaseModel):
    llm_api_key: str | None = Field(default=None, max_length=500, description="null / empty = forget the key")


class SecretsStatus(BaseModel):
    llm_key_set: bool


class OllamaStatus(BaseModel):
    running: bool = Field(description="The Ollama server answered")
    version: str | None = None
    models: list[str] = Field(default_factory=list, description="Installed models")
    model: str = Field(description="The configured model")
    has_model: bool = Field(description="The configured model is installed")


class LlmStatus(BaseModel):
    provider: Literal["auto", "off", "ollama", "openai_compatible", "anthropic"]
    active: Literal["ollama", "openai_compatible"] | None = Field(
        description="What classifies moments right now; null = rules only")
    reason: str | None = Field(default=None, description="Why nothing is active (e.g. ollama_not_running)")
    ollama: OllamaStatus


class LlmCheckResult(BaseModel):
    ok: bool
    models: list[str] = Field(default_factory=list, description="Model ids the key can use (first 50)")
    model_found: bool | None = Field(default=None, description="Is the chosen model among them (null = no model chosen)")


class SettingsView(BaseModel):
    settings: AppSettings
    projects_dir: str = Field(description="Effective projects folder")
    export_dir: str = Field(description="Effective export folder")
    cache_dir: str | None = Field(default=None, description="Effective shared cache folder (null = per project)")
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
    temp_c: float | None = None
    mem_used_bytes: int | None = None
    mem_total_bytes: int | None = None


class ProcessUsage(BaseModel):
    pid: int
    name: str
    label: str = Field(description="What it does, e.g. export / analysis / engine / app")
    cpu_percent: float = Field(description="% of the whole machine")
    rss_bytes: int
    task_id: str | None = Field(default=None, description="Task that started it (ffmpeg of a download, export...)")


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
    cpu_temp_c: float | None = Field(default=None, description="null when the OS does not expose it")
    cpu_peak_5m: float = 0
    ram_peak_5m: float = Field(default=0, description="% of RAM")
    gpu_peak_5m: float | None = None
    sampler_cpu_percent: float = Field(default=0, description="What the monitor itself costs, % of the machine")
    taken_at: float = 0


class EncoderInfo(BaseModel):
    id: str = Field(description="ffmpeg encoder name, e.g. h264_nvenc")
    kind: Literal["nvenc", "amf", "qsv", "videotoolbox", "cpu"]
    codec: Literal["h264", "hevc", "prores", "vp9"]
    label: str
    available: bool


class PauseState(BaseModel):
    paused: bool


class GpuAdapter(BaseModel):
    name: str
    vendor: Literal["nvidia", "amd", "intel", "apple", "other"]
    kind: Literal["integrated", "discrete"]


class GpuView(BaseModel):
    adapters: list[GpuAdapter]
    encoder: str = Field(description="Encoder that auto mode would use now, e.g. NVENC")


class UpdateInfo(BaseModel):
    current: str
    latest: str | None = None
    url: str | None = None
    has_update: bool = False
    configured: bool = Field(description="A release repository is set (engine/config/app.yaml)")
    error: str | None = None


class CacheInfo(BaseModel):
    path: str = Field(description="Shared cache folder, or the projects folder when the cache lives in projects")
    bytes: int
    files: int


class MoveRequest(BaseModel):
    kind: Literal["projects", "cache", "export"]
    path: str | None = Field(description="New folder; null = default")
    move: bool = Field(description="Move existing data to the new folder")
