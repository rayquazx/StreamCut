"""Clip editor: subtitle phrases, style, cuts, banner timing; ASS for preview and render; proxy video."""

from __future__ import annotations

import hashlib
import json
import logging
import threading
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

from ..composition.render import GRAPH_VERSION, EmojiOverlay, MusicInput, RenderSpec, render_clip
from ..composition.service import CompositionService
from ..detect.moments import MomentService
from ..cache import project_cache
from ..errors import EngineError
from ..media import ffmpeg
from ..projects import ProjectStore
from ..schemas import (
    ClipCompositionView,
    ClipEdit,
    ClipEditPut,
    ClipEditView,
    ClipTracks,
    CropPoint,
    Cue,
    MomentPatch,
    MusicInfo,
    Project,
    ProxyState,
    SubtitleStyle,
    TaskInfo,
    TaskStatus,
    TimeRange,
)
from ..subtitles import cues as cue_lib
from ..subtitles import emoji as emoji_lib
from ..subtitles import styles as style_lib
from ..subtitles.ass import Extras, build_ass
from ..subtitles.srt import build_srt
from ..subtitles.timemap import TimeMap
from ..tasks import TaskManager, ThreadProgress, run_in_thread
from . import music as music_lib
from . import tracks

log = logging.getLogger(__name__)

SUBS_DIR = "subs"
PROXIES_DIR = "proxies"
RENDERS_DIR = "renders"
PROXY_WIDTH = 540
MAX_SUB_FILES = 80
MAX_PROXIES = 12


@dataclass
class Context:
    p: Project
    moment_id: str
    start: float
    end: float
    auto_start: float
    auto_end: float
    edit: ClipEdit
    style: SubtitleStyle
    cues: list[Cue]
    tmap: TimeMap
    has_transcript: bool
    title: str = ""
    category: str | None = None


def _sha(value: Any) -> str:
    return hashlib.sha1(json.dumps(value, sort_keys=True, ensure_ascii=False, default=str).encode()).hexdigest()[:16]


def normalize_cuts(cuts: list[TimeRange], start: float, end: float) -> list[TimeRange]:
    """Sorted, merged, clipped to the clip; tiny cuts dropped."""
    out: list[TimeRange] = []
    for c in sorted(cuts, key=lambda c: c.start):
        a, b = max(min(c.start, c.end), start), min(max(c.start, c.end), end)
        if b - a < 0.05:
            continue
        if out and a <= out[-1].end:
            out[-1].end = max(out[-1].end, b)
        else:
            out.append(TimeRange(start=round(a, 3), end=round(b, 3)))
    return out


def normalize_cues(cues: list[Cue]) -> list[Cue]:
    out = []
    for c in sorted(cues, key=lambda c: c.start):
        words = sorted((w for w in c.words if w.w.strip()), key=lambda w: w.s)
        if not words:
            continue
        start = min(c.start, words[0].s)
        end = max(c.end, start + 0.1)
        out.append(Cue(id=c.id, start=round(start, 3), end=round(end, 3), words=words, emoji=c.emoji))
    return out


class EditorService:
    def __init__(self, store: ProjectStore, moments: MomentService, composition: CompositionService,
                 tasks: TaskManager) -> None:
        self.store = store
        self.moments = moments
        self.composition = composition
        self.tasks = tasks
        self._lock = threading.Lock()
        self._transcripts: dict[str, tuple[float, list[dict[str, Any]]]] = {}
        self._timelines: dict[str, tuple[float, dict[str, Any], bool]] = {}
        self._jobs: dict[str, str] = {}  # proxy/render key -> task id
        self._audio: dict[str, bool] = {}
        composition.decorate = self.decorate

    # --- data ----------------------------------------------------------------
    def _transcript(self, p: Project) -> list[dict[str, Any]] | None:
        path = Path(p.dir) / "analysis" / "transcribe.json"
        if not path.is_file():
            return None
        mtime = path.stat().st_mtime
        cached = self._transcripts.get(str(path))
        if cached and cached[0] == mtime:
            return cached[1]
        segments = json.loads(path.read_text(encoding="utf-8")).get("segments") or []
        self._transcripts[str(path)] = (mtime, segments)
        return segments

    def _timeline(self, p: Project) -> tuple[dict[str, Any] | None, bool]:
        """(timeline.json, has_chat), cached by mtime: a 6-hour VOD's timeline is several MB."""
        folder = Path(p.dir) / "analysis"
        path = folder / "timeline.json"
        if not path.is_file():
            return None, False
        mtime = path.stat().st_mtime
        cached = self._timelines.get(str(path))
        if not cached or cached[0] != mtime:
            chat = folder / "chat.json"
            has_chat = chat.is_file() and bool(json.loads(chat.read_text(encoding="utf-8")).get("has_chat"))
            cached = (mtime, json.loads(path.read_text(encoding="utf-8")), has_chat)
            self._timelines = {str(path): cached}  # one project at a time is enough
        return cached[1], cached[2]

    def _tracks_sync(self, project_id: str, start: float, end: float) -> ClipTracks:
        p = self.store.load(project_id)
        start = max(0.0, start)
        end = min(max(end, start + 0.1), start + tracks.MAX_SPAN_S)
        wav_path = self.store.resolve(p, p.paths.audio)
        if wav_path is None or not wav_path.is_file():
            raise EngineError("file_not_found", "audio.wav is missing, re-run the source step", 404,
                              params={"path": str(wav_path)})
        timeline, has_chat = self._timeline(p)
        return ClipTracks(
            start=start, end=end, wave_per_s=tracks.WAVE_PER_S,
            waveform=tracks.waveform(wav_path, start, end),
            chat=tracks.chat_activity(timeline, has_chat, start, end),
            words=[TimeRange(start=s, end=e) for s, e in tracks.word_bounds(self._transcript(p), start, end)],
        )

    async def tracks(self, project_id: str, start: float, end: float) -> ClipTracks:
        return await run_in_thread(lambda cancel: self._tracks_sync(project_id, start, end))

    def _frame(self, p: Project) -> tuple[int, int]:
        f = self.composition.get_batch(p.id).format
        return f.width, f.height

    def context(self, project_id: str, moment_id: str) -> Context:
        p = self.store.load(project_id)
        m = next((x for x in self.moments.list(project_id).moments if x.id == moment_id), None)
        if m is None:
            raise EngineError("moment_not_found", f"Moment {moment_id} not found", 404)
        edit = p.clip_edits.get(moment_id, ClipEdit())
        style_id = edit.style_id or p.composition.subtitle_style
        style = style_lib.effective_style(style_id, edit.style)
        w, h = self._frame(p)
        segments = self._transcript(p)
        if edit.cues is not None:
            cues = edit.cues
        elif segments is not None:
            cues = cue_lib.build_cues(segments, m.start, m.end, style, w, h, style_lib.defaults())
        else:
            cues = []
        if edit.emoji_auto:
            cues = emoji_lib.assign(cues, getattr(m.category, "value", m.category))
        tmap = TimeMap.build(m.start, m.end, normalize_cuts(edit.cuts, m.start, m.end))
        return Context(p, moment_id, m.start, m.end, m.auto_start, m.auto_end, edit, style, cues, tmap,
                       segments is not None, m.title, m.category)

    # --- ASS -----------------------------------------------------------------
    def ass_for(self, ctx: Context, view: ClipCompositionView) -> str:
        w, h = view.frame.width, view.frame.height
        box = view.clip.subtitles
        on = view.batch.subtitles_enabled and box is not None and box.enabled
        hook_box = view.clip.hook
        hook_on = view.batch.hook_enabled and (hook_box is None or hook_box.enabled)
        extras = Extras(
            hook_text=(ctx.edit.hook_text if ctx.edit.hook_text is not None else ctx.title) if hook_on else None,
            hook_box=hook_box, hook_until=min(view.batch.hook_duration, ctx.tmap.duration),
            progress=view.batch.progress, duration=ctx.tmap.duration,
        )
        return build_ass(ctx.cues if on else [], ctx.style, box, w, h, ctx.tmap, extras)

    def srt_for(self, project_id: str, view: ClipCompositionView) -> str:
        """SubRip of the clip's phrases in output time (empty without phrases)."""
        ctx = self.context(project_id, view.moment_id)
        return build_srt(ctx.cues, ctx.style, view.clip.subtitles, view.frame.width, view.frame.height, ctx.tmap)

    def emoji_placed(self, ctx: Context, view: ClipCompositionView) -> list[emoji_lib.Placed]:
        """Emoji over the phrases (only with emoji on and the subtitles shown, like the ASS)."""
        box = view.clip.subtitles
        if not ctx.edit.emoji_auto or not (view.batch.subtitles_enabled and box is not None and box.enabled):
            return []
        return emoji_lib.place(ctx.cues, ctx.style, box, view.frame.width, view.frame.height, ctx.tmap)

    def _write_ass(self, p: Project, moment_id: str, text: str) -> Path:
        folder = project_cache(p, SUBS_DIR)
        dst = folder / f"{moment_id}-{_sha(text)}.ass"
        if not dst.is_file():
            folder.mkdir(parents=True, exist_ok=True)
            tmp = dst.with_suffix(".tmp")
            tmp.write_text(text, encoding="utf-8")
            tmp.replace(dst)
            files = sorted(folder.glob("*.ass"), key=lambda f: f.stat().st_mtime)
            for old in files[:-MAX_SUB_FILES]:
                old.unlink(missing_ok=True)
        return dst

    async def ass_text(self, project_id: str, moment_id: str) -> str:
        view = await self.composition.view(project_id, moment_id)
        return self.ass_for(self.context(project_id, moment_id), view)

    # --- music -------------------------------------------------------------------
    def _music_path(self, ctx: Context) -> Path | None:
        m = ctx.edit.music
        if m is None:
            return None
        path = Path(ctx.p.dir) / "assets" / Path(m.asset).name
        return path if path.is_file() else None

    def _speech(self, ctx: Context) -> list[tuple[float, float]]:
        return music_lib.speech_intervals(ctx.cues, ctx.tmap)

    def _music_input(self, ctx: Context) -> MusicInput | None:
        path = self._music_path(ctx)
        m = ctx.edit.music
        if path is None or m is None:
            return None
        return MusicInput(path=path, offset=m.offset,
                          gain_expr=music_lib.volume_expr(self._speech(ctx), m.volume, m.duck_db))

    def upload_music(self, project_id: str, src: Path) -> MusicInfo:
        return music_lib.import_music(Path(self.store.load(project_id).dir), src)

    def apply_music_all(self, project_id: str, moment_id: str) -> int:
        """Copy this clip's music settings (or their absence) to every selected clip."""
        selected = [m.id for m in self.moments.list(project_id).moments if m.selected and m.id != moment_id]
        with self._lock:
            p = self.store.load(project_id)
            music = p.clip_edits.get(moment_id, ClipEdit()).music
            for mid in selected:
                edit = p.clip_edits.get(mid, ClipEdit())
                p.clip_edits[mid] = edit.model_copy(update={"music": music.model_copy() if music else None})
            self.store.save(p)
        return len(selected)

    # --- render hook (composition previews, proxy, render) ---------------------
    def decorate(self, p: Project, view: ClipCompositionView, spec: RenderSpec) -> RenderSpec:
        ctx = self.context(p.id, view.moment_id)
        tmap = ctx.tmap
        track = spec.track
        if track is not None and tmap.has_cuts:
            pts: dict[float, CropPoint] = {}
            for pt in track.points:
                t = round(tmap.to_out(view.start + pt.t), 3)
                pts[t] = CropPoint(t=t, cx=pt.cx, cy=pt.cy)
            track = track.model_copy(update={"points": [pts[k] for k in sorted(pts)]})
        banner_range = None
        if ctx.edit.banner_range is not None:
            banner_range = (tmap.to_out(ctx.edit.banner_range.start), tmap.to_out(ctx.edit.banner_range.end))
        ass = self.ass_for(ctx, view)
        return replace(
            spec, track=track, subtitles=self._write_ass(p, view.moment_id, ass), fonts_dir=style_lib.fonts_dir(),
            segments=tmap.relative(view.start), banner_range=banner_range,
            has_audio=self._has_audio(spec.video), music=self._music_input(ctx),
            emoji=[EmojiOverlay(e.path, e.start, e.end, e.x, e.y, e.size) for e in self.emoji_placed(ctx, view)],
        )

    def _has_audio(self, video: Path) -> bool:
        key = f"{video}|{video.stat().st_mtime if video.is_file() else 0}"
        if key not in self._audio:
            self._audio[key] = ffmpeg.probe(video).has_audio
        return self._audio[key]

    # --- view / save -------------------------------------------------------------
    def _proxy_key(self, view: ClipCompositionView, ctx: Context) -> str:
        comp = view.model_dump(mode="json", exclude={"warnings", "zones"})
        comp["clip"].pop("subtitles", None)
        comp["clip"].pop("banner", None)
        comp["batch"].pop("banner_asset", None)
        return _sha([GRAPH_VERSION, comp, ctx.tmap.segments, PROXY_WIDTH])

    def _proxy_path(self, p: Project, moment_id: str, key: str) -> Path:
        return project_cache(p, PROXIES_DIR) / f"{moment_id}-{key}.mp4"

    def _job_state(self, job_key: str) -> TaskInfo | None:
        tid = self._jobs.get(job_key)
        info = self.tasks.get(tid) if tid else None
        if info is None or info.status not in (TaskStatus.queued, TaskStatus.running):
            return None
        return info

    async def view(self, project_id: str, moment_id: str) -> ClipEditView:
        cview = await self.composition.view(project_id, moment_id)
        ctx = self.context(project_id, moment_id)
        key = self._proxy_key(cview, ctx)
        running = self._job_state(f"proxy/{project_id}/{moment_id}/{key}")
        banner = self.composition._banner_path(ctx.p, cview.clip)
        wm = self.composition._watermark_path(ctx.p)
        music_path = self._music_path(ctx)
        envelope, length = [], None
        if music_path is not None and ctx.edit.music is not None:
            envelope = music_lib.envelope(self._speech(ctx), ctx.tmap.duration, ctx.edit.music.duck_db)
            length = music_lib.music_length(music_path)
        return ClipEditView(
            moment_id=moment_id, start=ctx.start, end=ctx.end, auto_start=ctx.auto_start, auto_end=ctx.auto_end,
            duration=round(ctx.tmap.duration, 3),
            segments=[TimeRange(start=a, end=b) for a, b in ctx.tmap.segments],
            edit=ctx.edit, cues=ctx.cues, style=ctx.style, frame=cview.frame,
            subtitles=cview.clip.subtitles if cview.batch.subtitles_enabled else None,
            banner=cview.clip.banner if cview.batch.banner_enabled and banner is not None else None,
            banner_url_name=banner.name if banner is not None else None,
            warnings=cview.warnings, zones=cview.zones,
            proxy=ProxyState(key=key, ready=self._proxy_path(ctx.p, moment_id, key).is_file(),
                             task_id=running.id if running else None),
            has_transcript=ctx.has_transcript, hook_enabled=cview.batch.hook_enabled, hook_title=ctx.title,
            watermark_url_name=wm.name if wm is not None else None,
            watermark=cview.clip.watermark if wm is not None else None, watermark_opacity=cview.batch.watermark_opacity,
            music_envelope=envelope, music_length=length,
            emoji_events=emoji_lib.events(self.emoji_placed(ctx, cview), cview.frame.width, cview.frame.height),
        )

    async def put(self, project_id: str, moment_id: str, body: ClipEditPut) -> ClipEditView:
        if body.start is not None or body.end is not None:
            self.moments.patch(project_id, moment_id, MomentPatch(start=body.start, end=body.end))
        ctx = self.context(project_id, moment_id)
        edit = body.edit.model_copy(deep=True)
        if edit.style_id is not None and edit.style_id not in {s.id for s in style_lib.list_styles()}:
            raise EngineError("invalid_style", f"Unknown subtitle style {edit.style_id}", 400)
        edit.cuts = normalize_cuts(edit.cuts, ctx.start, ctx.end)
        if edit.music is not None:
            edit.music.asset = Path(edit.music.asset).name  # always a file of <project>/assets
        if edit.banner_range is not None:
            a = max(min(edit.banner_range.start, edit.banner_range.end), ctx.start)
            b = min(max(edit.banner_range.start, edit.banner_range.end), ctx.end)
            edit.banner_range = TimeRange(start=round(a, 3), end=round(b, 3)) if b - a >= 0.1 else None
        if edit.cues is not None:
            edit.cues = normalize_cues(edit.cues)
            new_style = style_lib.effective_style(edit.style_id or ctx.p.composition.subtitle_style, edit.style)
            if (new_style.words_per_line, new_style.max_lines) != (ctx.style.words_per_line, ctx.style.max_lines):
                w, h = self._frame(ctx.p)
                edit.cues = cue_lib.regroup(edit.cues, new_style, w, h, style_lib.defaults(), ctx.end)
        with self._lock:
            p = self.store.load(project_id)
            p.clip_edits[moment_id] = edit
            self.store.save(p)
        return await self.view(project_id, moment_id)

    # --- proxy / render tasks -------------------------------------------------
    def _submit(self, kind: str, job_key: str, project_id: str, moment_id: str, dst: Path, *, proxy: bool) -> TaskInfo:
        running = self._job_state(job_key)
        if running is not None:
            return running

        async def job(progress: Any) -> None:
            bridge = ThreadProgress(progress)
            await self.composition.ensure_video(project_id, moment_id)  # fast mode: wait for the clip's piece
            view = await self.composition.view(project_id, moment_id)

            def run(cancel: threading.Event) -> None:
                spec = self.composition.spec(project_id, view, cancel, PROXY_WIDTH if proxy else None)
                if proxy:  # the editor plays the music itself (volume changes need no new proxy)
                    spec = replace(spec, music=None)
                render_clip(spec, dst, cancel, with_overlays=not proxy,
                            preset="ultrafast" if proxy else "veryfast", crf=26 if proxy else 20,
                            on_progress=lambda v: bridge(v, stage=kind))

            await run_in_thread(run)
            if proxy:
                files = sorted(dst.parent.glob("*.mp4"), key=lambda f: f.stat().st_mtime)
                for old in files[:-MAX_PROXIES]:
                    old.unlink(missing_ok=True)
            progress(1.0, stage=kind)

        info = self.tasks.submit(kind, job, ref=project_id)
        self._jobs[job_key] = info.id
        return info

    async def ensure_proxy(self, project_id: str, moment_id: str) -> ClipEditView:
        view = await self.view(project_id, moment_id)
        if not view.proxy.ready and view.proxy.task_id is None:
            p = self.store.load(project_id)
            key = view.proxy.key
            info = self._submit("proxy", f"proxy/{project_id}/{moment_id}/{key}", project_id, moment_id,
                                self._proxy_path(p, moment_id, key), proxy=True)
            view.proxy.task_id = info.id
        return view

    def proxy_file(self, project_id: str, moment_id: str, key: str) -> Path:
        p = self.store.load(project_id)
        path = self._proxy_path(p, moment_id, Path(key).name)
        if not path.is_file():
            raise EngineError("file_not_found", "Proxy is not ready", 404)
        return path

    def render(self, project_id: str, moment_id: str) -> TaskInfo:
        p = self.store.load(project_id)
        dst = Path(p.dir) / RENDERS_DIR / f"{moment_id}.mp4"
        return self._submit("render", f"render/{project_id}/{moment_id}", project_id, moment_id, dst, proxy=False)
