"""Fast mode: the source video in pieces, only around the clips that are really used.

A link project in fast mode has the audio (analysis), the chat and a light <=360p preview, but no full video.
When a clip needs real frames (composition, editor, export), the piece around it is downloaded in the chosen
quality: yt-dlp `download_ranges` -> `sections/sec-<from>-<to>.mp4`. The piece starts on a keyframe near the
asked second, so its real start is measured by matching its audio against `audio.wav` (normalized cross
correlation): subtitles and cuts then land on the same frames as with the full video.

`locate()` is the single entry point for "which file shows source seconds [a, b]": the full video when there
is one, else a covering piece and its base (source second of the piece's 0).
"""

from __future__ import annotations

import asyncio
import logging
import threading
from collections.abc import Iterable
from pathlib import Path

import numpy as np

from ..analysis import wav
from ..errors import EngineError
from ..media import ffmpeg
from ..media.tools import require_tool
from ..projects import ProjectStore
from ..schemas import Project, SourceKind, TaskInfo, TaskTransfer, VideoSection
from ..tasks import ProgressFn, TaskManager, ThreadProgress, run_in_thread
from . import ytdlp

log = logging.getLogger(__name__)

SECTIONS_DIR = "sections"
PAD_S = 10.0  # extra seconds on each side: small trims in the editor need no new download
JOIN_GAP_S = 30.0  # two clips closer than this share one piece
COVER_TOL_S = 0.05
MATCH_SKIP_S = 1.0  # the first second of a piece may hold a broken GOP / silence from the cut
MATCH_TEMPLATE_S = 20.0
MATCH_SEARCH_S = 20.0  # keyframes are 2 s apart on Twitch, up to ~5 s on YouTube
MIN_MATCH = 0.5
TASK_KIND = "sections"


def video_ref(project_id: str) -> str:
    """Background video tasks (preview, pieces) of a project: not the project's own ref, so they never
    block its analysis or re-scoring."""
    return f"video:{project_id}"


# --- pure helpers -------------------------------------------------------------------


def merge_ranges(ranges: Iterable[tuple[float, float]], duration: float | None = None, pad: float = PAD_S,
                 join_gap: float = JOIN_GAP_S) -> list[tuple[float, float]]:
    """Padded, clamped to [0, duration], sorted; ranges closer than join_gap become one."""
    padded = sorted((max(0.0, a - pad), b + pad if duration is None else min(duration, b + pad))
                    for a, b in ranges if b > a)
    out: list[tuple[float, float]] = []
    for a, b in padded:
        if out and a - out[-1][1] <= join_gap:
            out[-1] = (out[-1][0], max(out[-1][1], b))
        else:
            out.append((a, b))
    return [(round(a, 3), round(b, 3)) for a, b in out]


def covering(sections: Iterable[VideoSection], start: float, end: float) -> VideoSection | None:
    for s in sections:
        if s.start <= start + COVER_TOL_S and s.end >= end - COVER_TOL_S:
            return s
    return None


def missing(sections: list[VideoSection], ranges: Iterable[tuple[float, float]]) -> list[tuple[float, float]]:
    return [(a, b) for a, b in ranges if covering(sections, a, b) is None]


def match_offset(template: np.ndarray, reference: np.ndarray) -> tuple[int, float] | None:
    """Where `template` sits in `reference`: (sample index, normalized correlation -1..1)."""
    n, m = len(template), len(reference)
    if n == 0 or m < n:
        return None
    t = template.astype(np.float64) - float(np.mean(template))
    tn = float(np.linalg.norm(t))
    if tn < 1e-6:  # silence: nothing to match
        return None
    ref = reference.astype(np.float64)
    size = 1 << int(np.ceil(np.log2(m + n)))
    corr = np.fft.irfft(np.fft.rfft(ref, size) * np.conj(np.fft.rfft(t, size)), size)[: m - n + 1]
    c1 = np.concatenate([[0.0], np.cumsum(ref)])
    c2 = np.concatenate([[0.0], np.cumsum(ref * ref)])
    s1, s2 = c1[n:] - c1[:-n], c2[n:] - c2[:-n]
    energy = np.sqrt(np.maximum(s2 - s1 * s1 / n, 1e-12))
    score = corr / (energy * tn)
    i = int(np.argmax(score))
    return i, float(score[i])


def measure_start(piece: Path, wav_path: Path, nominal: float, cancel: threading.Event) -> float:
    """Source second at the piece's 0, found by its audio; `nominal` (the asked start) if nothing matches."""
    tmp = piece.with_name(piece.stem + ".match.wav")
    try:
        ffmpeg._run_ffmpeg(
            ["-i", str(piece), "-t", f"{MATCH_SKIP_S + MATCH_TEMPLATE_S + 1:.1f}", "-map", "0:a:0", "-vn",
             "-ac", "1", "-ar", str(wav.SAMPLE_RATE), "-c:a", "pcm_s16le", "-f", "wav", str(tmp)],
            None, cancel,
        )
        template = wav.read_range(tmp, MATCH_SKIP_S, MATCH_SKIP_S + MATCH_TEMPLATE_S)
    finally:
        tmp.unlink(missing_ok=True)
    ref_start = max(0.0, nominal + MATCH_SKIP_S - MATCH_SEARCH_S)
    reference = wav.read_range(wav_path, ref_start, nominal + MATCH_SKIP_S + MATCH_TEMPLATE_S + MATCH_SEARCH_S)
    found = match_offset(template, reference)
    if found is None or found[1] < MIN_MATCH:
        log.warning("piece %s: audio match failed (%s), using the asked start %.2f", piece.name,
                    f"{found[1]:.2f}" if found else "silence", nominal)
        return nominal
    start = ref_start + found[0] / wav.SAMPLE_RATE - MATCH_SKIP_S
    log.info("piece %s: starts at %.3f (asked %.3f, match %.2f)", piece.name, start, nominal, found[1])
    return round(start, 3)


# --- service --------------------------------------------------------------------------


class SectionService:
    def __init__(self, store: ProjectStore, tasks: TaskManager) -> None:
        self.store = store
        self.tasks = tasks
        self._locks: dict[str, asyncio.Lock] = {}
        self._wanted: dict[str, list[tuple[float, float]]] = {}
        self._task_ids: dict[str, str] = {}

    @staticmethod
    def full_video(store: ProjectStore, p: Project) -> Path | None:
        video = store.resolve(p, p.paths.video)
        return video if video is not None and video.is_file() else None

    def is_partial(self, p: Project) -> bool:
        """Fast mode and the full video is not there (yet)."""
        return p.source.kind == SourceKind.url and p.source.fast_mode and self.full_video(self.store, p) is None

    def locate(self, p: Project, start: float, end: float) -> tuple[Path, float] | None:
        """(file, base): the file showing source seconds [start, end]; file time = source time - base."""
        full = self.full_video(self.store, p)
        if full is not None:
            return full, 0.0
        s = covering(p.sections, start, end)
        if s is None:
            return None
        path = Path(p.dir) / s.file
        return (path, s.start) if path.is_file() else None

    def any_piece(self, p: Project) -> Path | None:
        for s in p.sections:
            path = Path(p.dir) / s.file
            if path.is_file():
                return path
        return None

    def active_task(self, project_id: str) -> TaskInfo | None:
        tid = self._task_ids.get(project_id)
        info = self.tasks.get(tid) if tid else None
        return info if info is not None and info.status.value in ("queued", "running") else None

    def request(self, project_id: str, ranges: Iterable[tuple[float, float]]) -> TaskInfo | None:
        """Queue the pieces for these source ranges in the background; None when nothing is missing."""
        p = self.store.load(project_id)
        if not self.is_partial(p):
            return None
        need = missing(p.sections, list(ranges))
        if not need:
            return None
        wanted = self._wanted.setdefault(project_id, [])
        wanted.extend(r for r in need if r not in wanted)
        active = self.active_task(project_id)
        if active is not None:
            return active
        task = self.tasks.submit(TASK_KIND, self._job(project_id), ref=video_ref(project_id))
        self._task_ids[project_id] = task.id
        return task

    def _job(self, project_id: str):
        async def job(progress: ProgressFn) -> None:
            progress(0.0, stage="sections")
            while self._wanted.get(project_id):
                ranges, self._wanted[project_id] = self._wanted[project_id], []
                await self.fetch(project_id, ranges, progress)
            progress(1.0, stage="sections")

        return job

    async def fetch(self, project_id: str, ranges: Iterable[tuple[float, float]],
                    progress: ProgressFn | None = None) -> None:
        """Download what is missing for these ranges now (the export waits on it). One project at a time,
        so the background task and an export never fetch the same piece twice."""
        lock = self._locks.setdefault(project_id, asyncio.Lock())
        async with lock:
            p = self.store.load(project_id)
            if not self.is_partial(p):
                return
            todo = merge_ranges(missing(p.sections, list(ranges)), p.metadata.duration_s)
            todo = missing(p.sections, todo)  # a padded piece may already be there
            for i, (a, b) in enumerate(todo):
                await self._fetch_one(project_id, a, b, i, len(todo), progress)

    async def _fetch_one(self, project_id: str, a: float, b: float, i: int, n: int,
                         progress: ProgressFn | None) -> None:
        p = self.store.load(project_id)
        if not p.source.url or not p.source.quality_id:
            raise EngineError("source_not_ready", "The project has no link to download from", 409)
        wav_path = self.store.resolve(p, p.paths.audio)
        if wav_path is None or not wav_path.is_file():
            raise EngineError("file_not_found", "audio.wav is missing, re-run the source step", 404)
        folder = Path(p.dir) / SECTIONS_DIR
        folder.mkdir(parents=True, exist_ok=True)
        stem = f"sec-{int(a * 1000)}-{int(b * 1000)}"
        url, qid, ffmpeg_path = p.source.url, p.source.quality_id, require_tool("ffmpeg")
        tp = ThreadProgress(progress) if progress is not None else None

        def report(f: float, t: TaskTransfer | None, _stage: str) -> None:
            if tp is not None:
                tp((i + f) / n, stage="sections", transfer=t)

        def run(cancel: threading.Event) -> VideoSection:
            path = ytdlp.download_section(url, qid, folder, stem, a, b, ffmpeg_path, cancel, report)
            start = measure_start(path, wav_path, a, cancel)
            length = ffmpeg.probe(path).duration_s
            return VideoSection(file=f"{SECTIONS_DIR}/{path.name}", start=start, end=round(start + length, 3),
                                size_bytes=path.stat().st_size)

        section = await run_in_thread(run)
        fresh = self.store.load(project_id)
        fresh.sections = [s for s in fresh.sections if s.file != section.file] + [section]
        self.store.save(fresh, touch=False)
        log.info("project %s: piece %s covers %.1f..%.1f", project_id, section.file, section.start, section.end)
