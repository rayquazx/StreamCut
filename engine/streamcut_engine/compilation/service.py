"""Compilations: the top clips of a category / period / streamer joined into one longer video.

Every clip is rendered by the export path itself (CompositionService.spec + the editor hook, loudness,
the chosen encoder with its CPU fallback) into a temporary folder next to the result, so a clip looks
exactly as its own export. Then:
  - transition "none" and all parts alike (size, fps, codecs, audio layout, encoder) -> concat demuxer,
    stream copy: no second encode;
  - otherwise one ffmpeg pass: each part fitted into the compilation frame (blurred fill when the
    aspect differs), the same fps and audio, then concat or a crossfade chain (xfade + acrossfade).
An optional 2 s title card (ASS through libass, the bundled fonts) opens the video. Chapters go into
the file (mp4 chapters) and into <name>.chapters.txt for a YouTube description; <name>.txt holds the
title, chapters and hashtags. Records: <data dir>/compilations.json (env STREAMCUT_COMPILATIONS_FILE).
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import shutil
import subprocess
import threading
import time
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from ..analysis.cache import write_json_atomic
from ..composition.render import filter_path, run_clip
from ..composition.service import CompositionService, normalize_format
from ..detect.moments import MomentService
from ..editor.service import EditorService
from ..errors import EngineError
from ..export.command import audio_args, out_size, size_estimate_bytes, video_kbps
from ..export.naming import clean, unique_path
from ..export.service import ExportService, Run
from ..library.index import LibraryIndex
from ..media import encoders
from ..media.tools import NO_WINDOW, require_tool
from ..models import data_dir
from ..posts import rules as post_rules
from ..projects import ProjectStore
from ..resources import governor
from ..schemas import ExportJob, ExportSettings, LibraryQuery
from ..schemas.export import TaskItem
from ..schemas.compilation import (
    ClipRef,
    Compilation,
    CompilationClip,
    CompilationPick,
    CompilationPicked,
    CompilationRequest,
)
from ..settings import SettingsStore
from ..storage import ensure_free_space
from ..subtitles.styles import fonts_dir
from ..tasks import ProgressFn, TaskManager, run_in_thread

log = logging.getLogger(__name__)

KEEP_MAX = 50
FADE_S = 0.5
INTRO_S = 2.0
FOLDER = "компиляции"
FORMATS = {"9:16": (1080, 1920), "16:9": (1920, 1080), "1:1": (1080, 1080)}
FILL = "0x0b0b0f"


def compilations_file() -> Path:
    env = os.environ.get("STREAMCUT_COMPILATIONS_FILE")
    return Path(env) if env else data_dir() / "compilations.json"


def frame_for(fmt: str, first_frame: tuple[int, int], resolution: str) -> tuple[int, int]:
    """The compilation frame: the chosen aspect, or the first clip's, at 1080p / 4K by the short side."""
    w, h = FORMATS.get(fmt, first_frame)
    return out_size(w, h, resolution)


def chapter_time(t: float) -> str:
    s = int(round(t))
    h, rem = divmod(s, 3600)
    m, sec = divmod(rem, 60)
    return f"{h}:{m:02d}:{sec:02d}" if h else f"{m}:{sec:02d}"


def starts(durations: list[float], fade: float) -> list[float]:
    """Where each part starts in the result (parts overlap by `fade` with a crossfade)."""
    out, t = [], 0.0
    for d in durations:
        out.append(round(t, 3))
        t += d - fade
    return out


def chapters_text(clips: list[CompilationClip]) -> str:
    """YouTube description chapters: the first one at 0:00 (the intro belongs to the first clip)."""
    lines = []
    for i, c in enumerate(clips):
        lines.append(f"{chapter_time(0 if i == 0 else (c.at or 0))} {c.title}")
    return "\n".join(lines) + "\n"


def ffmetadata(title: str, clips: list[CompilationClip], total: float) -> str:
    def esc(s: str) -> str:
        return "".join("\\" + ch if ch in "=;#\\\n" else ch for ch in s)

    out = [";FFMETADATA1", f"title={esc(title)}"]
    for i, c in enumerate(clips):
        start = 0.0 if i == 0 else (c.at or 0.0)
        end = clips[i + 1].at if i + 1 < len(clips) and clips[i + 1].at is not None else total
        out += ["[CHAPTER]", "TIMEBASE=1/1000", f"START={int(start * 1000)}", f"END={int((end or total) * 1000)}",
                f"title={esc(c.title)}"]
    return "\n".join(out) + "\n"


def intro_ass(title: str, w: int, h: int) -> str:
    fs = max(24, int(min(w, h) * 0.11))  # long titles wrap (WrapStyle 0)
    text = title.replace("\\", "\\\\").replace("{", "(").replace("}", ")").replace("\n", " ")
    return "\n".join([
        "[Script Info]", "ScriptType: v4.00+", f"PlayResX: {w}", f"PlayResY: {h}", "WrapStyle: 0",
        "ScaledBorderAndShadow: yes", "",
        "[V4+ Styles]",
        "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, "
        "Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, "
        "MarginR, MarginV, Encoding",
        f"Style: Title,Montserrat Black,{fs},&H00FFFFFF,&H00FFFFFF,&H00ED3A7C,&H80000000,-1,0,0,0,100,100,0,0,1,"
        f"{max(2, fs // 14)},0,5,{w // 12},{w // 12},0,1",
        "",
        "[Events]",
        "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text",
        f"Dialogue: 0,0:00:00.00,0:00:{INTRO_S:05.2f},Title,,0,0,0,,{{\\fad(250,300)}}{text}",
        "",
    ])


@dataclass
class Part:
    path: Path
    duration: float
    probe: dict[str, Any]
    encoder: str | None = None


def probe(path: Path) -> dict[str, Any]:
    out = subprocess.run(
        [require_tool("ffprobe"), "-v", "error", "-show_entries",
         "stream=codec_type,codec_name,profile,width,height,pix_fmt,r_frame_rate,sample_rate,channels:format=duration",
         "-of", "json", str(path)],
        capture_output=True, text=True, encoding="utf-8", errors="replace", creationflags=NO_WINDOW,
    ).stdout
    data = json.loads(out or "{}")
    v = next((s for s in data.get("streams", []) if s.get("codec_type") == "video"), {})
    a = next((s for s in data.get("streams", []) if s.get("codec_type") == "audio"), None)
    return {
        "w": v.get("width"), "h": v.get("height"), "fps": v.get("r_frame_rate"), "vcodec": v.get("codec_name"),
        "profile": v.get("profile"), "pix": v.get("pix_fmt"),
        "acodec": a.get("codec_name") if a else None, "rate": a.get("sample_rate") if a else None,
        "channels": a.get("channels") if a else None,
        "duration": float((data.get("format") or {}).get("duration") or 0),
    }


def can_copy(parts: list[Part], frame: tuple[int, int], transition: str) -> bool:
    """Stream copy only when nothing differs between the parts (the concat demuxer does not convert)."""
    if transition != "none" or not parts:
        return False
    first = parts[0].probe
    if (first["w"], first["h"]) != frame or first["acodec"] is None:
        return False
    return all(p.probe == {**first, "duration": p.probe["duration"]} and p.encoder == parts[0].encoder for p in parts)


def join_graph(parts: list[Part], frame: tuple[int, int], fps: int, fade: float) -> str:
    """Fit every part into the frame, same fps / audio, then concat (fade 0) or a crossfade chain."""
    w, h = frame
    g: list[str] = []
    for i, p in enumerate(parts):
        same = (p.probe["w"], p.probe["h"]) == frame
        if same:
            g.append(f"[{i}:v]setsar=1,fps={fps},format=yuv420p,settb=AVTB,setpts=PTS-STARTPTS[v{i}]")
        else:  # another aspect: the clip fitted over a blurred, cropped copy of itself
            g.append(f"[{i}:v]split[bg{i}][fg{i}];"
                     f"[bg{i}]scale={w}:{h}:force_original_aspect_ratio=increase,crop={w}:{h},boxblur=24:2[bb{i}];"
                     f"[fg{i}]scale={w}:{h}:force_original_aspect_ratio=decrease[ff{i}];"
                     f"[bb{i}][ff{i}]overlay=(W-w)/2:(H-h)/2,setsar=1,fps={fps},format=yuv420p,settb=AVTB,"
                     f"setpts=PTS-STARTPTS[v{i}]")
        if p.probe["acodec"]:
            g.append(f"[{i}:a]aformat=sample_rates=48000:channel_layouts=stereo,asetpts=PTS-STARTPTS[a{i}]")
        else:
            g.append(f"anullsrc=r=48000:cl=stereo,atrim=0:{p.duration:.3f}[a{i}]")
    n = len(parts)
    if fade <= 0 or n == 1:
        g.append("".join(f"[v{i}][a{i}]" for i in range(n)) + f"concat=n={n}:v=1:a=1[vout][aout]")
        return ";".join(g)
    v, a, t = "v0", "a0", 0.0
    for i in range(1, n):
        t += parts[i - 1].duration - fade
        vo, ao = ("vout", "aout") if i == n - 1 else (f"x{i}", f"y{i}")
        g.append(f"[{v}][v{i}]xfade=transition=fade:duration={fade}:offset={t:.3f}[{vo}]")
        g.append(f"[{a}][a{i}]acrossfade=d={fade}[{ao}]")
        v, a = vo, ao
    return ";".join(g)


class CompilationService:
    def __init__(self, store: ProjectStore, moments: MomentService, composition: CompositionService,
                 editor: EditorService, export: ExportService, library: LibraryIndex, tasks: TaskManager,
                 settings: SettingsStore, path: Path | None = None) -> None:
        self.store = store
        self.moments = moments
        self.composition = composition
        self.editor = editor
        self.export = export
        self.library = library
        self.tasks = tasks
        self.settings = settings
        self.path = path or compilations_file()
        self._lock = threading.Lock()
        self._records: dict[str, Compilation] = {}
        self._load()

    # --- records ---------------------------------------------------------------------
    def _load(self) -> None:
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8")) if self.path.is_file() else []
        except (OSError, ValueError) as exc:
            log.warning("compilations list unreadable: %s", exc)
            raw = []
        for item in raw:
            try:
                c = Compilation(**item)
            except ValueError as exc:
                log.warning("compilation record skipped: %s", exc)
                continue
            if c.status in ("queued", "running"):  # the app closed during it
                c.status, c.error_code, c.error, c.task_id = "failed", "interrupted", "Interrupted", None
            self._records[c.id] = c

    def _save(self) -> None:
        with self._lock:
            items = sorted(self._records.values(), key=lambda c: c.created_at, reverse=True)[:KEEP_MAX]
            self._records = {c.id: c for c in items}
            try:
                write_json_atomic(self.path, [c.model_dump(mode="json") for c in items])
            except OSError as exc:
                log.warning("compilations list not written: %s", exc)

    def list(self) -> list[Compilation]:
        return sorted((c.model_copy(deep=True) for c in self._records.values()),
                      key=lambda c: c.created_at, reverse=True)

    def get(self, cid: str) -> Compilation:
        c = self._records.get(cid)
        if c is None:
            raise EngineError("compilation_not_found", "No such compilation", 404)
        return c

    def delete(self, cid: str) -> list[Compilation]:
        """Forget the record (the video file stays where it is)."""
        c = self.get(cid)
        if c.status in ("queued", "running"):
            raise EngineError("compilation_running", "The compilation is still being built", 409)
        self._records.pop(cid, None)
        self._save()
        return self.list()

    # --- picking -----------------------------------------------------------------------
    def pick(self, q: CompilationPick) -> CompilationPicked:
        page = self.library.search(LibraryQuery(
            category=q.category, streamer=q.streamer, date_from=q.date_from, date_to=q.date_to,
            selected=q.selected_only, sort="score", limit=200,
        ))
        chosen, total = [], 0.0
        for clip in page.items:
            d = max(0.0, clip.end - clip.start)
            if total + d > q.max_total_s:
                continue
            chosen.append(clip)
            total += d
            if len(chosen) >= q.top_n:
                break
        return CompilationPicked(clips=chosen, total_s=round(total, 1))

    # --- start -------------------------------------------------------------------------
    def _clip(self, ref: ClipRef) -> CompilationClip:
        p = self.store.load(ref.project_id)
        m = next((x for x in self.moments.list(ref.project_id).moments if x.id == ref.moment_id), None)
        if m is None:
            raise EngineError("moment_not_found", f"Moment {ref.moment_id} not found", 404)
        dur = round(self.editor.context(ref.project_id, ref.moment_id).tmap.duration, 2)
        cat = m.category.value if hasattr(m.category, "value") else str(m.category)
        return CompilationClip(project_id=ref.project_id, moment_id=ref.moment_id, title=m.title,
                               streamer=p.metadata.channel, category=cat, duration=dur)

    def _export_settings(self, req: CompilationRequest) -> ExportSettings:
        return ExportSettings(preset="custom", container="mp4", codec="h264", resolution=req.resolution, fps=req.fps,
                              quality="high", loudnorm=req.loudnorm, srt=False, captions=False)

    def output_dir(self) -> Path:
        return self.settings.export_dir() / FOLDER

    def start(self, req: CompilationRequest) -> Compilation:
        refs = list({(r.project_id, r.moment_id): r for r in req.clips}.values())  # no clip twice
        if not refs:
            raise EngineError("compilation_empty", "No clips for the compilation", 400)
        clips = [self._clip(r) for r in refs]
        req = req.model_copy(update={"clips": refs})
        total = sum(c.duration for c in clips)
        out = self.output_dir()
        out.mkdir(parents=True, exist_ok=True)
        # the parts and the joined file exist together until the end
        ensure_free_space(out, int(size_estimate_bytes(self._export_settings(req), total + INTRO_S) * 2.4))
        c = Compilation(id=uuid.uuid4().hex[:10], title=req.title.strip(), created_at=time.time(), settings=req,
                        clips=clips)
        self._records[c.id] = c
        if self.composition.sections is not None:  # fast-mode projects: the clips' pieces download meanwhile
            by_project: dict[str, list[tuple[float, float]]] = {}
            for ref in refs:
                m = next(x for x in self.moments.list(ref.project_id).moments if x.id == ref.moment_id)
                by_project.setdefault(ref.project_id, []).append((m.start, m.end))
            for pid, ranges in by_project.items():
                try:
                    self.composition.sections.request(pid, ranges)
                except EngineError as exc:  # a project with the full video needs no pieces
                    log.debug("sections for %s: %s", pid, exc.message)
        info = self.tasks.submit("compilation", lambda progress: self._run(c, progress), ref=f"compilation:{c.id}")
        c.task_id = info.id
        self._save()
        return c.model_copy(deep=True)

    # --- the task ------------------------------------------------------------------------
    def _items(self, c: Compilation, final: tuple[str, float]) -> list[TaskItem]:
        items = [TaskItem(id=f"{i}", status=x.status, progress=round(x.progress, 3), detail=x.title)
                 for i, x in enumerate(c.clips)]
        items.append(TaskItem(id="join", status=final[0], progress=round(final[1], 3)))  # type: ignore[arg-type]
        return items

    async def _run(self, c: Compilation, progress: ProgressFn) -> None:
        started = time.monotonic()
        c.status = "running"
        self._save()
        out = self.output_dir()
        tmp = out / f".{c.id}.parts"
        final = ["queued", 0.0]
        total = sum(x.duration for x in c.clips) or 1.0
        join_share = 0.25  # of the whole task, worst case (re-encode); a stream copy finishes it at once

        def push() -> None:
            done = sum(x.duration * (1.0 if x.status in ("done", "failed") else x.progress) for x in c.clips)
            value = (1 - join_share) * done / total + join_share * float(final[1])
            running = next((x.title for x in c.clips if x.status == "running"), None)
            progress(min(value, 0.999), stage=running or ("join" if final[0] == "running" else None),
                     items=self._items(c, (str(final[0]), float(final[1]))))

        try:
            tmp.mkdir(parents=True, exist_ok=True)
            s = self._export_settings(c.settings)
            parts: list[Part] = []
            frame: tuple[int, int] | None = None
            for i, clip in enumerate(c.clips):
                clip.status, clip.progress = "running", 0.0
                push()
                part = await self._render_clip(clip, i, s, tmp, push)
                if frame is None:
                    frame = frame_for(c.settings.format, (part.probe["w"], part.probe["h"]), c.settings.resolution)
                parts.append(part)
                clip.status, clip.progress = "done", 1.0
                push()
            assert frame is not None
            if c.settings.intro:
                intro = await run_in_thread(lambda cancel: self._intro(c, frame, parts[0], s, tmp, cancel))
                parts.insert(0, intro)
            fade = FADE_S if c.settings.transition == "fade" else 0.0
            at = starts([p.duration for p in parts], fade)
            offset = 1 if c.settings.intro else 0
            for i, clip in enumerate(c.clips):
                clip.at = at[i + offset]
            length = round(sum(p.duration for p in parts) - fade * (len(parts) - 1), 3)
            name = clean(c.title, 80) or "compilation"
            dst = unique_path(out, f"{name}.mp4", set())
            meta = tmp / "chapters.ffmeta"
            meta.write_text(ffmetadata(c.title, c.clips, length), encoding="utf-8")
            copy = can_copy(parts, frame, c.settings.transition)
            final[0] = "running"

            def on_join(v: float) -> None:
                final[1] = v

            def join(cancel: threading.Event) -> None:
                if copy:
                    self._join_copy(parts, meta, dst, length, cancel, on_join)
                else:
                    self._join_encode(parts, meta, dst, frame, s, fade, length, cancel, on_join)

            ticker = asyncio.create_task(self._tick(push))
            try:
                await run_in_thread(join)
            finally:
                ticker.cancel()
            final[0], final[1] = "done", 1.0
            c.file, c.duration, c.reencoded = str(dst), length, not copy
            c.size_bytes = dst.stat().st_size
            c.chapters_file = self._write_text(dst.with_name(dst.stem + ".chapters.txt"), chapters_text(c.clips))
            c.caption_file = self._write_text(dst.with_suffix(".txt"), self._caption(c))
            c.status, c.seconds = "done", round(time.monotonic() - started, 1)
            push()
            log.info("compilation %s -> %s (%d clips, %.1fs, %s)", c.id, dst, len(c.clips), length,
                     "re-encoded" if not copy else "stream copy")
        except asyncio.CancelledError:
            c.status = "cancelled"
            for x in c.clips:
                if x.status in ("queued", "running"):
                    x.status = "cancelled"
            raise
        except EngineError as exc:
            c.status, c.error, c.error_code = "failed", exc.message, exc.code
            raise
        except Exception as exc:
            c.status, c.error, c.error_code = "failed", str(exc) or type(exc).__name__, "internal"
            raise
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
            self._save()

    @staticmethod
    async def _tick(push) -> None:  # the join reports from a thread: publish its progress regularly
        while True:
            await asyncio.sleep(0.5)
            push()

    async def _render_clip(self, clip: CompilationClip, i: int, s: ExportSettings, tmp: Path, push) -> Part:
        await self.composition.ensure_video(clip.project_id, clip.moment_id)
        view = await self.composition.view(clip.project_id, clip.moment_id)
        job = ExportJob(moment_id=clip.moment_id, index=i + 1, title=clip.title, duration=clip.duration)
        run = Run(project_id=clip.project_id, settings=s, output_dir=tmp, jobs={})
        dst = tmp / f"{i + 1:03d}.mp4"
        ticker = asyncio.create_task(self._follow(job, clip, push))
        try:
            await run_in_thread(lambda cancel: self.export._render(run, job, view, dst, cancel, s))
        finally:
            ticker.cancel()
        info = await run_in_thread(lambda _: probe(dst))
        return Part(dst, info["duration"] or clip.duration, info, job.encoder)

    @staticmethod
    async def _follow(job: ExportJob, clip: CompilationClip, push) -> None:
        while True:
            await asyncio.sleep(0.5)
            clip.progress = job.progress
            push()

    def _encoder(self) -> encoders.Encoder:
        st = self.settings.current
        return encoders.select("h264", st.encoder, st.gpu)

    def _encode(self, build, cancel: threading.Event, dst: Path, dur: float, on_progress) -> str:
        """Run with the chosen encoder; a hardware encoder that fails right at the start -> the CPU."""
        enc = self._encoder()
        reached = [0.0]

        def track(v: float) -> None:
            reached[0] = v
            if on_progress:
                on_progress(v)

        try:
            run_clip(build(enc), dur, dst, cancel, track)
            return enc.label
        except EngineError as exc:
            if not enc.hardware or exc.code != "ffmpeg_failed" or cancel.is_set() or reached[0] >= 0.03:
                raise
            log.warning("%s failed on a compilation step, retrying on the CPU: %s", enc.id, exc.message[-300:])
            cpu = encoders.cpu_encoder("h264")
            run_clip(build(cpu), dur, dst, cancel, track)
            return cpu.label

    def _intro(self, c: Compilation, frame: tuple[int, int], first: Part, s: ExportSettings, tmp: Path,
               cancel: threading.Event) -> Part:
        """The title card, encoded like the clips so the parts can still be joined without re-encoding."""
        w, h = frame
        ass = tmp / "intro.ass"
        ass.write_text(intro_ass(c.title, w, h), encoding="utf-8")
        fps = first.probe["fps"] or str(s.fps)
        layout = "mono" if first.probe["channels"] == 1 else "stereo"
        rate = first.probe["rate"] or "48000"
        dst = tmp / "000-intro.mp4"
        vf = f"subtitles={filter_path(ass)}:fontsdir={filter_path(fonts_dir())},format=yuv420p"

        def build(enc: encoders.Encoder) -> list[str]:
            return ["-f", "lavfi", "-i", f"color=c={FILL}:s={w}x{h}:r={fps}:d={INTRO_S}",
                    "-f", "lavfi", "-i", f"anullsrc=r={rate}:cl={layout}", "-t", f"{INTRO_S}",
                    "-vf", vf, "-map", "0:v", "-map", "1:a",
                    *encoders.video_args(enc, kbps=video_kbps(s), quality=s.quality),
                    *audio_args(s), "-ar", str(rate), "-movflags", "+faststart", str(dst.with_name("000-intro.part.mp4"))]

        label = self._encode(build, cancel, dst, INTRO_S, None)
        info = probe(dst)
        return Part(dst, info["duration"] or INTRO_S, info, label)

    def _join_copy(self, parts: list[Part], meta: Path, dst: Path, length: float, cancel: threading.Event,
                   on_progress) -> None:
        listing = meta.with_name("parts.txt")
        listing.write_text("".join("file '" + str(p.path).replace("\\", "/").replace("'", "'\\''") + "'\n"
                                   for p in parts), encoding="utf-8")
        args = ["-f", "concat", "-safe", "0", "-i", str(listing), "-i", str(meta),
                "-map", "0", "-map_metadata", "1", "-map_chapters", "1", "-c", "copy",
                "-movflags", "+faststart", str(dst.with_name(dst.stem + ".part.mp4"))]
        governor.wait_if_paused(cancel)
        run_clip(args, length, dst, cancel, on_progress)

    def _join_encode(self, parts: list[Part], meta: Path, dst: Path, frame: tuple[int, int], s: ExportSettings,
                     fade: float, length: float, cancel: threading.Event, on_progress) -> None:
        graph = join_graph(parts, frame, s.fps, fade)
        inputs: list[str] = []
        for p in parts:
            inputs += ["-i", str(p.path)]
        meta_idx = len(parts)
        threads = governor.threads() if governor.limited() else None

        def build(enc: encoders.Encoder) -> list[str]:
            return [*inputs, "-i", str(meta), "-filter_complex", graph, "-map", "[vout]", "-map", "[aout]",
                    "-map_metadata", str(meta_idx), "-map_chapters", str(meta_idx),
                    *encoders.video_args(enc, kbps=video_kbps(s), quality=s.quality, threads=threads),
                    "-r", str(s.fps), *audio_args(s), "-movflags", "+faststart",
                    str(dst.with_name(dst.stem + ".part.mp4"))]

        governor.wait_if_paused(cancel)
        self._encode(build, cancel, dst, length, on_progress)

    # --- text files -------------------------------------------------------------------------
    @staticmethod
    def _write_text(path: Path, text: str) -> str | None:
        try:
            tmp = path.with_name(path.stem + ".part" + path.suffix)
            tmp.write_text(text, encoding="utf-8")
            tmp.replace(path)
            return str(path)
        except OSError as exc:
            log.warning("compilation text file %s not written: %s", path, exc)
            return None

    def _language(self, c: Compilation) -> str:
        langs: dict[str, int] = {}
        for x in c.clips:
            try:
                p = self.store.load(x.project_id)
            except EngineError:
                continue
            lang = post_rules.lang_of(p.analysis.language if p.analysis else None)
            langs[lang] = langs.get(lang, 0) + 1
        return max(langs, key=lambda k: langs[k]) if langs else "ru"

    def _caption(self, c: Compilation) -> str:
        cfg = post_rules.config()
        lang = self._language(c)
        tags: list[str] = []
        for cat in dict.fromkeys(x.category for x in c.clips):
            tags += list(((cfg.get("categories") or {}).get(cat) or {}).get(lang, {}).get("tags") or [])[:2]
        tags += [x.streamer for x in c.clips if x.streamer]
        tags += list(((cfg.get("platforms") or {}).get("youtube") or {}).get("tags", {}).get(lang) or [])
        clean_tags = list(dict.fromkeys(t for t in (post_rules.norm_tag(t) for t in tags) if t))[:8]
        return f"{c.title}\n\n{chapters_text(c.clips)}\n" + " ".join(f"#{t}" for t in clean_tags) + "\n"
