"""Background music ducking driven by the transcript (not a sidechain compressor).

Speech intervals come from the clip's words in output time. The same intervals give
the preview envelope (piecewise-linear points the app applies to an <audio> volume) and
the export gain (an ffmpeg `volume` expression), so the preview sounds like the file and
the result is deterministic.
"""

from __future__ import annotations

import json
import shutil
import subprocess
import time
from functools import lru_cache
from pathlib import Path

from ..errors import EngineError
from ..media.tools import NO_WINDOW, require_tool
from ..schemas import Cue, GainPoint, MusicInfo
from ..subtitles.timemap import TimeMap

MERGE_GAP_S = 0.6  # pauses shorter than this keep the music down
ATTACK_S = 0.15  # music fades down before the first word
RELEASE_S = 0.4  # and comes back up after the last one
MUSIC_EXTENSIONS = (".mp3", ".wav", ".m4a", ".aac", ".ogg", ".flac", ".opus")
MUSIC_PREFIX = "music-"


def speech_intervals(cues: list[Cue], tmap: TimeMap) -> list[tuple[float, float]]:
    """Output-time intervals where speech is heard (words inside cuts are dropped)."""
    raw: list[tuple[float, float]] = []
    for cue in cues:
        for w in cue.words:
            raw.extend(tmap.visible(w.s, max(w.e, w.s + 0.05)))
    raw.sort()
    out: list[tuple[float, float]] = []
    for a, b in raw:
        # merge short pauses, and gaps where the release and the next attack would overlap
        if out and a - out[-1][1] < max(MERGE_GAP_S, ATTACK_S + RELEASE_S):
            out[-1] = (out[-1][0], max(out[-1][1], b))
        else:
            out.append((a, b))
    return [(round(a, 3), round(b, 3)) for a, b in out]


def duck_gain(duck_db: float) -> float:
    return 10 ** (min(duck_db, 0.0) / 20)


def _trap(t: float, a: float, b: float) -> float:
    """1 inside [a, b], linear ramps ATTACK_S before and RELEASE_S after, 0 elsewhere."""
    return min(max(min((t - (a - ATTACK_S)) / ATTACK_S, ((b + RELEASE_S) - t) / RELEASE_S), 0.0), 1.0)


def gain_at(t: float, intervals: list[tuple[float, float]], duck_db: float) -> float:
    k = 1 - duck_gain(duck_db)
    return 1 - k * min(1.0, sum(_trap(t, a, b) for a, b in intervals))


def envelope(intervals: list[tuple[float, float]], duration: float, duck_db: float) -> list[GainPoint]:
    """Breakpoints of gain_at over [0, duration]; linear between them."""
    ts = {0.0, round(duration, 3)}
    for a, b in intervals:
        ts.update((a - ATTACK_S, a, b, b + RELEASE_S))
    pts = [GainPoint(t=round(t, 3), g=round(gain_at(t, intervals, duck_db), 4))
           for t in sorted(ts) if 0.0 <= t <= duration]
    # drop points in the middle of flat runs
    out: list[GainPoint] = []
    for i, p in enumerate(pts):
        if 0 < i < len(pts) - 1 and pts[i - 1].g == p.g == pts[i + 1].g:
            continue
        out.append(p)
    return out


def volume_expr(intervals: list[tuple[float, float]], volume: float, duck_db: float) -> str:
    """ffmpeg `volume` expression of gain_at(t) * volume: a flat sum of trapezoids (no deep nesting)."""
    k = 1 - duck_gain(duck_db)
    if not intervals or k <= 0:
        return f"{volume:.4f}"
    traps = "+".join(
        f"clip(min((t-{a - ATTACK_S:.3f})/{ATTACK_S},({b + RELEASE_S:.3f}-t)/{RELEASE_S}),0,1)" for a, b in intervals
    )
    return f"{volume:.4f}*(1-{k:.4f}*min(1,{traps}))"


# --- files -------------------------------------------------------------------------


@lru_cache(maxsize=64)
def _probe(path: str, mtime_ns: int) -> float:
    out = subprocess.run(
        [require_tool("ffprobe"), "-v", "error", "-select_streams", "a:0", "-show_entries",
         "stream=codec_type:format=duration", "-of", "json", path],
        capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60, creationflags=NO_WINDOW,
    )
    data = json.loads(out.stdout or "{}")
    try:
        duration = float((data.get("format") or {}).get("duration") or 0)
    except ValueError:
        duration = 0.0
    if out.returncode != 0 or not data.get("streams") or duration <= 0:
        raise EngineError("file_unreadable", f"Not an audio file: {path}", 422, params={"path": path})
    return round(duration, 3)


def music_length(path: Path) -> float:
    return _probe(str(path), path.stat().st_mtime_ns)


def import_music(project_dir: Path, src: Path) -> MusicInfo:
    """Copy the user's file into <project>/assets (the project stays self-contained)."""
    if not src.is_file():
        raise EngineError("file_not_found", f"File not found: {src}", 404, params={"path": str(src)})
    ext = src.suffix.lower()
    if ext not in MUSIC_EXTENSIONS:
        raise EngineError("unsupported_format", "Unsupported music format", 400, params={"ext": ext})
    folder = project_dir / "assets"
    folder.mkdir(parents=True, exist_ok=True)
    dst = folder / f"{MUSIC_PREFIX}{int(time.time() * 1000)}{ext}"
    shutil.copy2(src, dst)
    try:
        duration = music_length(dst)
    except EngineError:
        dst.unlink(missing_ok=True)
        raise
    return MusicInfo(asset=dst.name, duration=duration)
