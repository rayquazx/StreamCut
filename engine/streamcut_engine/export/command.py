"""The ffmpeg command of one export: pure function of (render spec, export settings, encoder).

Kept separate from the queue so it can be checked for every preset without running ffmpeg.
"""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path
from typing import Any

from ..analysis.config import load_yaml
from ..composition.render import RenderSpec, clip_args, even
from ..media import encoders
from ..schemas import ExportPreset, ExportSettings

PRESETS_FILE = "presets.yaml"


def presets_config() -> dict[str, Any]:
    return load_yaml(PRESETS_FILE)


def load_presets() -> list[ExportPreset]:
    return [ExportPreset(**p) for p in presets_config().get("presets") or []]


def preset_of(s: ExportSettings) -> ExportPreset | None:
    return next((p for p in load_presets() if p.id == s.preset), None)


def loudness_target() -> dict[str, float]:
    t = presets_config().get("loudness") or {}
    return {"integrated": float(t.get("integrated", -14)), "true_peak": float(t.get("true_peak", -1)),
            "lra": float(t.get("lra", 11))}


def codec_for(s: ExportSettings) -> str:
    if s.container == "webm":
        return "vp9"
    if s.container == "mp4" and s.codec == "prores":
        return "h264"
    return s.codec


def out_size(frame_w: int, frame_h: int, resolution: str) -> tuple[int, int]:
    """1080p / 4K by the short side: 9:16 -> 1080x1920 / 2160x3840."""
    short = 2160 if resolution == "4k" else 1080
    k = short / min(frame_w, frame_h)
    return even(frame_w * k), even(frame_h * k)


def video_kbps(s: ExportSettings) -> int:
    """Bitrate of the preset for this resolution; custom settings use the defaults (x1.5 at 60 fps)."""
    preset = preset_of(s)
    if preset and preset.video_kbps and s.resolution in preset.video_kbps:
        return int(preset.video_kbps[s.resolution])
    base = dict(presets_config().get("custom_video_kbps") or {}).get(s.resolution) or (28_000 if s.resolution == "4k" else 8_000)
    return int(base * (1.5 if s.fps == 60 else 1.0))


def size_estimate_bytes(s: ExportSettings, seconds: float) -> int:
    kbps = video_kbps(s) * (12 if codec_for(s) == "prores" else 1) + 192
    return int(seconds * kbps * 1000 / 8)


def audio_args(s: ExportSettings) -> list[str]:
    if s.container == "webm":
        return ["-c:a", "libopus", "-b:a", "160k", "-ar", "48000"]
    return ["-c:a", "aac", "-b:a", "192k", "-ar", "48000"]


def output_fps(target: int, source_fps: float | None) -> int:
    """The preset's fps, but never above the source (30 fps stream + 60 fps preset -> 30, no duplicated frames).
    target 0 = as the source: 60 for a 50+ fps stream, else 30."""
    if target == 0:
        target = 60 if source_fps and source_fps >= 50 else 30
    if source_fps and source_fps + 1 < target:
        return max(1, round(source_fps))
    return target


def export_args(spec: RenderSpec, s: ExportSettings, enc: encoders.Encoder, out_path: Path, *,
                threads: int | None = None, audio_filter: str | None = None) -> tuple[list[str], float, RenderSpec]:
    """Full ffmpeg arguments for one clip (scaled to the export resolution) and the output duration."""
    w, h = out_size(spec.out_w, spec.out_h, s.resolution)
    spec = replace(spec, out_w=w, out_h=h)
    args, dur = clip_args(
        spec, out_path,
        video_args=encoders.video_args(enc, kbps=video_kbps(s), quality=s.quality, threads=threads),
        audio_args=audio_args(s), audio_filter=audio_filter, fps=output_fps(s.fps, spec.source_fps),
        container_args=[] if s.container == "webm" else ["-movflags", "+faststart"],
    )
    return args, dur, spec
