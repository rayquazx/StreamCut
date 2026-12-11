"""ffprobe / ffmpeg wrappers. All functions are blocking: call them via run_in_thread."""

from __future__ import annotations

import json
import logging
import os
import re
import subprocess
import threading
import time
from collections import deque
from collections.abc import Callable
from pathlib import Path

from ..config import AUDIO_SAMPLE_RATE
from ..errors import EngineError
from ..schemas import MediaInfo
from .tools import NO_WINDOW, require_tool

log = logging.getLogger(__name__)


class Cancelled(Exception):
    """Raised inside worker threads when the cancel event is set."""


def _parse_rate(rate: str | None) -> float | None:
    if not rate or rate == "0/0":
        return None
    try:
        num, _, den = rate.partition("/")
        value = float(num) / float(den or 1)
    except (ValueError, ZeroDivisionError):
        return None
    return round(value, 3) if value > 0 else None


def _to_float(value: object) -> float | None:
    try:
        return float(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return None


def probe(path: Path, require_video: bool = True) -> MediaInfo:
    """Read container/stream info with ffprobe. require_video=False: an audio-only file (fast mode)."""
    if not path.is_file():
        raise EngineError("file_not_found", f"File not found: {path}", 404, params={"path": str(path)})
    ffprobe = require_tool("ffprobe")
    cmd = [ffprobe, "-v", "error", "-print_format", "json", "-show_format", "-show_streams", str(path)]
    try:
        res = subprocess.run(
            cmd, capture_output=True, text=True, encoding="utf-8", errors="replace",
            timeout=60, creationflags=NO_WINDOW,
        )
    except subprocess.TimeoutExpired as exc:
        raise EngineError("file_unreadable", f"ffprobe timed out on {path}", 422) from exc
    if res.returncode != 0:
        raise EngineError("file_unreadable", f"ffprobe failed: {res.stderr.strip()[-500:]}", 422)
    data = json.loads(res.stdout or "{}")
    fmt = data.get("format", {})
    streams = data.get("streams", [])
    video = next(
        (s for s in streams if s.get("codec_type") == "video" and not s.get("disposition", {}).get("attached_pic")),
        None,
    )
    audio = next((s for s in streams if s.get("codec_type") == "audio"), None)
    if video is None and require_video:
        raise EngineError("no_video_stream", f"No video stream in {path}", 422)
    main = video or audio or {}

    duration = _to_float(fmt.get("duration")) or _to_float(main.get("duration")) or 0.0
    if duration <= 0:
        raise EngineError("file_unreadable", f"Unknown duration: {path}", 422)
    return MediaInfo(
        path=str(path),
        container=fmt.get("format_name"),
        duration_s=round(duration, 3),
        size_bytes=int(fmt.get("size") or path.stat().st_size),
        width=video.get("width") if video else None,
        height=video.get("height") if video else None,
        fps=(_parse_rate(video.get("avg_frame_rate")) or _parse_rate(video.get("r_frame_rate"))) if video else None,
        video_codec=video.get("codec_name") if video else None,
        audio_codec=audio.get("codec_name") if audio else None,
        audio_channels=audio.get("channels") if audio else None,
        audio_sample_rate=int(audio["sample_rate"]) if audio and audio.get("sample_rate") else None,
        has_audio=audio is not None,
    )


# A running ffmpeg whose -progress output stops moving for this long is stuck (a dead network
# input, a driver hang): it is killed and started again, at most STALL_RETRIES times.
STALL_S = 60.0
STALL_RETRIES = 2
_URL_QUERY = re.compile(r"(https?://[^?\s]+)\?\S*")


def _cmd_for_log(cmd: list[str]) -> str:
    """Full command line for engine.log; signed URL queries (tokens) are cut off."""
    return subprocess.list2cmdline([_URL_QUERY.sub(r"\1?…", a) for a in cmd])


class _Stalled(Exception):
    pass


def _run_ffmpeg(
    args: list[str],
    duration_s: float | None,
    cancel: threading.Event,
    on_progress: Callable[[float], None] | None = None,
    stall_s: float | None = None,
) -> None:
    """Run ffmpeg with `-progress pipe:1`, report 0..1, kill the process tree on cancel.

    Done = exit code 0 (never "progress reached 100 %"). A stalled run is retried, then ffmpeg_stalled."""
    from ..resources import governor

    ffmpeg = require_tool("ffmpeg")
    if governor.limited() and "-threads" not in args and args:
        args = [*args[:-1], "-threads", str(governor.threads()), args[-1]]  # output option, before the output path
    cmd = [ffmpeg, "-nostdin", "-hide_banner", "-loglevel", "error", "-y", "-progress", "pipe:1", "-nostats", *args]
    limit = STALL_S if stall_s is None else stall_s
    log.info("ffmpeg: %s", _cmd_for_log(cmd))
    for attempt in range(STALL_RETRIES + 1):
        try:
            _run_once(cmd, duration_s, cancel, on_progress, limit)
            return
        except _Stalled:
            log.warning("ffmpeg made no progress for %.0f s: killed (attempt %d of %d)",
                        limit, attempt + 1, STALL_RETRIES + 1)
    raise EngineError(
        "ffmpeg_stalled", f"ffmpeg made no progress for {limit:.0f} s, {STALL_RETRIES + 1} attempts", 500,
        params={"seconds": int(limit), "attempts": STALL_RETRIES + 1},
    )


def _run_once(
    cmd: list[str],
    duration_s: float | None,
    cancel: threading.Event,
    on_progress: Callable[[float], None] | None,
    stall_s: float,
) -> None:
    from ..resources import governor, kill_tree

    started = time.monotonic()
    proc = subprocess.Popen(
        cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
        encoding="utf-8", errors="replace", creationflags=NO_WINDOW,
    )
    governor.register(proc)
    stderr_tail: deque[str] = deque(maxlen=20)
    reader = threading.Thread(target=lambda: stderr_tail.extend(proc.stderr or []), daemon=True)
    reader.start()  # stderr is drained continuously: a full pipe can never block ffmpeg
    last_change = [time.monotonic()]
    stalled = threading.Event()

    # Cancellation and the stall check must work even if ffmpeg prints nothing for a while.
    def watch() -> None:
        while proc.poll() is None:
            if cancel.wait(0.2):
                kill_tree(proc.pid)
                return
            if governor.paused or governor.waiting_for_memory:
                last_change[0] = time.monotonic()  # a suspended ffmpeg is not stuck
            elif time.monotonic() - last_change[0] > stall_s:
                stalled.set()
                kill_tree(proc.pid)
                return

    threading.Thread(target=watch, daemon=True).start()
    assert proc.stdout is not None
    last_values: dict[str, str] = {}
    for line in proc.stdout:
        key, _, value = line.strip().partition("=")
        if key in ("out_time_us", "total_size", "frame") and last_values.get(key) != value:
            last_values[key] = value
            last_change[0] = time.monotonic()
        if key == "out_time_us" and duration_s and on_progress and value.isdigit():
            on_progress(min(int(value) / 1e6 / duration_s, 1.0))
    proc.wait()
    governor.unregister(proc)
    reader.join(timeout=2)
    detail = "".join(stderr_tail).strip()[-800:]
    if cancel.is_set():
        log.info("ffmpeg cancelled after %.1f s", time.monotonic() - started)
        raise Cancelled()
    if stalled.is_set():
        if detail:
            log.warning("ffmpeg output before the stall: %s", detail)
        raise _Stalled()
    if proc.returncode != 0:
        log.warning("ffmpeg exited with %s after %.1f s: %s", proc.returncode, time.monotonic() - started, detail)
        raise EngineError("ffmpeg_failed", f"ffmpeg exited with {proc.returncode}: {detail}", 500)
    log.info("ffmpeg done in %.1f s%s", time.monotonic() - started, f" (stderr: {detail[-300:]})" if detail else "")


def extract_audio(
    src: Path,
    dst: Path,
    duration_s: float | None,
    cancel: threading.Event,
    on_progress: Callable[[float], None] | None = None,
) -> Path:
    """First audio track -> 16 kHz mono PCM WAV (whisper input). Atomic: tmp + rename."""
    tmp = dst.with_name(dst.stem + ".tmp.wav")
    try:
        _run_ffmpeg(
            [
                "-i", str(src), "-map", "0:a:0", "-vn",
                "-ac", "1", "-ar", str(AUDIO_SAMPLE_RATE), "-c:a", "pcm_s16le",
                "-rf64", "auto", "-f", "wav", str(tmp),
            ],
            duration_s,
            cancel,
            on_progress,
        )
        os.replace(tmp, dst)
    finally:
        tmp.unlink(missing_ok=True)
    return dst


def make_frame(src: Path, dst: Path, at_s: float, width: int, cancel: threading.Event) -> Path:
    """Grab one frame at `at_s`, at most `width` px wide, as JPEG."""
    dst.parent.mkdir(parents=True, exist_ok=True)
    _run_ffmpeg(
        [
            "-ss", f"{max(at_s, 0):.3f}", "-i", str(src), "-frames:v", "1",
            "-vf", f"scale='min({width},iw)':-2", "-q:v", "3", str(dst),
        ],
        None,
        cancel,
    )
    if not dst.is_file():
        raise EngineError("ffmpeg_failed", "Frame was not created", 500)
    return dst


def make_poster(src: Path, dst: Path, duration_s: float | None, cancel: threading.Event) -> Path:
    """Frame from the middle of the video, max 640 px wide."""
    return make_frame(src, dst, (duration_s or 0) / 2, 640, cancel)


def is_fragmented_mp4(path: Path, max_atoms: int = 64) -> bool:
    """True for fragmented MP4 (HLS downloads, OBS 30+ default): no global index, so every ffmpeg
    open has to walk all fragment headers (~15 s for a 3-hour file). Reads only top-level box headers."""
    import struct

    if path.suffix.lower() not in (".mp4", ".m4v", ".mov"):
        return False
    try:
        size = path.stat().st_size
        with open(path, "rb") as f:
            pos = 0
            for _ in range(max_atoms):
                if pos + 8 > size:
                    return False
                f.seek(pos)
                head = f.read(16)
                box_size, kind = struct.unpack(">I4s", head[:8])
                if box_size == 1:
                    box_size = struct.unpack(">Q", head[8:16])[0]
                elif box_size == 0:
                    return False
                if kind == b"moof":
                    return True
                if box_size < 8:
                    return False
                pos += box_size
    except (OSError, struct.error):
        return False
    return False


def remux_indexed(
    src: Path, dst: Path, duration_s: float | None, cancel: threading.Event,
    on_progress: Callable[[float], None] | None = None,
) -> Path:
    """Copy streams into a regular MP4 with one index (no re-encoding). Atomic: tmp + rename."""
    tmp = dst.with_name(dst.stem + ".indexing" + dst.suffix)
    try:
        _run_ffmpeg(["-i", str(src), "-map", "0:v:0", "-map", "0:a?", "-c", "copy", str(tmp)], duration_s, cancel, on_progress)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise
    os.replace(tmp, dst)
    return dst
