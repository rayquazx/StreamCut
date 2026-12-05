"""Video encoders: probe hardware encoders once per session, pick by preference with a CPU fallback."""

from __future__ import annotations

import logging
import subprocess
import sys
import threading
from dataclasses import dataclass

from ..schemas import EncoderInfo
from .tools import NO_WINDOW, require_tool

log = logging.getLogger(__name__)

HW_ORDER = ["nvenc", "amf", "qsv", "videotoolbox"]
LABELS = {"nvenc": "NVENC", "amf": "AMD AMF", "qsv": "Intel Quick Sync", "videotoolbox": "VideoToolbox", "cpu": "CPU"}


@dataclass(frozen=True)
class Encoder:
    id: str
    kind: str  # nvenc | amf | qsv | videotoolbox | cpu
    codec: str  # h264 | hevc | prores | vp9

    @property
    def label(self) -> str:
        return LABELS[self.kind]

    @property
    def hardware(self) -> bool:
        return self.kind != "cpu"


def _hw_id(kind: str, codec: str) -> str:
    return f"{codec}_{kind}"


CPU_ENCODERS = {"h264": "libx264", "hevc": "libx265", "prores": "prores_ks", "vp9": "libvpx-vp9"}

_lock = threading.Lock()
_probed: dict[str, bool] = {}


def _probe(encoder_id: str) -> bool:
    """Encode half a second of synthetic video: the encoder exists AND the device works."""
    with _lock:
        if encoder_id in _probed:
            return _probed[encoder_id]
    try:
        r = subprocess.run(
            [require_tool("ffmpeg"), "-nostdin", "-hide_banner", "-loglevel", "error", "-f", "lavfi",
             "-i", "color=c=gray:s=640x360:r=30:d=0.5", "-pix_fmt", "yuv420p", "-c:v", encoder_id, "-f", "null", "-"],
            capture_output=True, timeout=20, creationflags=NO_WINDOW,
        )
        ok = r.returncode == 0
    except (OSError, subprocess.SubprocessError):
        ok = False
    log.info("encoder probe %s: %s", encoder_id, "ok" if ok else "unavailable")
    with _lock:
        _probed[encoder_id] = ok
    return ok


def reset_probe_cache() -> None:
    with _lock:
        _probed.clear()


def candidates(codec: str) -> list[Encoder]:
    if codec in ("prores", "vp9"):
        return []  # CPU only
    kinds = [k for k in HW_ORDER if k != "videotoolbox" or sys.platform == "darwin"]
    return [Encoder(_hw_id(k, codec), k, codec) for k in kinds]


def select(codec: str, preference: str, gpu: str = "auto") -> Encoder:
    """auto: first working hardware encoder (on the chosen GPU kind, if any); a named kind if it works;
    otherwise the CPU encoder. gpu = integrated / discrete is strict: a laptop user who asked for the
    integrated GPU (battery, heat) never gets the discrete one silently."""
    cpu = Encoder(CPU_ENCODERS[codec], "cpu", codec)
    if preference == "cpu":
        return cpu
    adapters = None
    if preference == "auto" and gpu in ("integrated", "discrete"):
        from .gpus import encoder_device_kind, list_gpus

        adapters = list_gpus()
    for enc in candidates(codec):
        if preference not in ("auto", enc.kind):
            continue
        if adapters is not None:
            from .gpus import encoder_device_kind

            if encoder_device_kind(enc.kind, adapters) != gpu:
                continue
        if _probe(enc.id):
            return enc
    return cpu


def cpu_encoder(codec: str) -> Encoder:
    return Encoder(CPU_ENCODERS[codec], "cpu", codec)


def list_encoders() -> list[EncoderInfo]:
    out = []
    for codec in ("h264", "hevc"):
        for enc in candidates(codec):
            out.append(EncoderInfo(id=enc.id, kind=enc.kind, codec=codec, label=enc.label, available=_probe(enc.id)))  # type: ignore[arg-type]
    for codec, name in CPU_ENCODERS.items():
        out.append(EncoderInfo(id=name, kind="cpu", codec=codec, label="CPU", available=True))  # type: ignore[arg-type]
    return out


def video_args(enc: Encoder, *, kbps: int, quality: str = "high", threads: int | None = None) -> list[str]:
    """Encoder arguments. kbps is the target (hardware / VP9) or the cap (x264 / x265 use CRF)."""
    if quality == "standard":
        kbps = int(kbps * 0.6)
    br, maxrate, buf = f"{kbps}k", f"{int(kbps * 1.5)}k", f"{kbps * 2}k"
    t = ["-threads", str(threads)] if threads else []
    high = quality == "high"
    if enc.kind == "nvenc":  # p6 + cq 19 ~ x264 crf 18 slow
        return ["-c:v", enc.id, "-preset", "p6" if high else "p5", "-tune", "hq", "-rc", "vbr", "-cq", "19" if high else "23",
                "-b:v", br, "-maxrate", maxrate, "-bufsize", buf, "-pix_fmt", "yuv420p"]
    if enc.kind == "amf":
        return ["-c:v", enc.id, "-quality", "quality", "-rc", "vbr_peak", "-b:v", br, "-maxrate", maxrate, "-pix_fmt", "yuv420p"]
    if enc.kind == "qsv":
        return ["-c:v", enc.id, "-preset", "slower", "-global_quality", "19" if high else "23", "-b:v", br, "-maxrate", maxrate,
                "-pix_fmt", "nv12"]
    if enc.kind == "videotoolbox":
        return ["-c:v", enc.id, "-b:v", br, "-maxrate", maxrate, "-pix_fmt", "yuv420p"]
    if enc.codec == "prores":
        return ["-c:v", "prores_ks", "-profile:v", "2", "-pix_fmt", "yuv422p10le", *t]
    if enc.codec == "vp9":
        return ["-c:v", "libvpx-vp9", "-b:v", br, "-maxrate", maxrate, "-crf", "31", "-row-mt", "1", "-deadline", "good",
                "-cpu-used", "4", "-pix_fmt", "yuv420p", *t]
    if enc.codec == "hevc":
        return ["-c:v", "libx265", "-preset", "medium", "-crf", "20" if high else "24", "-tag:v", "hvc1", "-pix_fmt", "yuv420p", *t]
    # high: crf 18 + slow (visually lossless for short vertical clips); the preset bitrate stays the cap
    return ["-c:v", "libx264", "-preset", "slow" if high else "medium", "-crf", "18" if high else "23",
            "-maxrate", maxrate, "-bufsize", buf, "-pix_fmt", "yuv420p", *t]
