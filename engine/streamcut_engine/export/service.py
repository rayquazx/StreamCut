"""Export queue: render the batch's clips into the export folder, one task with per-clip progress.

Each clip goes through the same render path as previews (CompositionService.spec + editor hook),
then: optional two-pass loudness, the chosen encoder (hardware with a CPU fallback), container.
Clips run in parallel up to Settings.parallel_exports; the global pause suspends them; a single
clip can be cancelled or retried without touching the others.
"""

from __future__ import annotations

import asyncio
import json
import logging
import threading
import time
from collections import deque
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from ..analysis.cache import write_json_atomic
from ..detect.moments import MomentService
from ..composition.render import RenderSpec, part_path, run_clip
from ..composition.service import CompositionService
from ..editor.service import EditorService
from ..errors import EngineError
from ..media import encoders
from ..projects import ProjectStore
from ..resources import governor
from ..schemas import (
    ApprovedProject,
    ApprovedSummary,
    ExportJob,
    ExportSettings,
    ExportState,
    MomentPatch,
    Project,
    ProjectStatus,
    TaskInfo,
)
from ..schemas.composition import SafePlatform
from ..schemas.export import ExportPreset, TaskItem, job_key
from ..settings import SettingsStore
from ..storage import ensure_free_space
from ..tasks import ProgressFn, TaskManager, run_in_thread
from . import loudness
from .fit import fit_end, words_between
from .command import codec_for, export_args, load_presets, loudness_target, preset_of, size_estimate_bytes
from .naming import clean, render_name, unique_path

log = logging.getLogger(__name__)

STATE_FILE = "export.json"
UNFINISHED = ("queued", "running")


@dataclass
class Run:
    project_id: str
    settings: ExportSettings
    output_dir: Path
    jobs: dict[str, ExportJob]
    task_id: str | None = None
    pending: deque[str] = field(default_factory=deque)
    handles: dict[str, asyncio.Task[None]] = field(default_factory=dict)
    taken: set[str] = field(default_factory=set)
    started: dict[str, float] = field(default_factory=dict)
    taken_dirs: dict[Path, set[str]] = field(default_factory=dict)

    def taken_in(self, folder: Path) -> set[str]:
        """File names claimed in a platform subfolder during this batch."""
        return self.taken_dirs.setdefault(folder, set())


class ExportService:
    def __init__(self, store: ProjectStore, moments: MomentService, composition: CompositionService,
                 editor: EditorService, tasks: TaskManager, settings: SettingsStore) -> None:
        self.store = store
        self.moments = moments
        self.composition = composition
        self.editor = editor
        self.tasks = tasks
        self.settings = settings
        self._runs: dict[str, Run] = {}
        self._lock = threading.Lock()
        self.posts: Any = None  # PostsService (main wires it): <clip>.txt with the platform's caption

    # --- settings ------------------------------------------------------------------
    def get_settings(self, project_id: str) -> ExportSettings:
        return self.store.load(project_id).export

    def put_settings(self, project_id: str, s: ExportSettings) -> ExportSettings:
        with self._lock:
            p = self.store.load(project_id)
            self._follow_safe_zones(p, p.export, s)
            p.export = s
            self.store.save(p)
        return s

    @staticmethod
    def _follow_safe_zones(p: Project, old: ExportSettings, new: ExportSettings) -> None:
        """Composition's safe zones follow the platform preset, unless the user picked other zones there."""
        if old.preset == new.preset:
            return
        zones = {pr.id: pr.safe_platform for pr in load_presets()}
        was, now = zones.get(old.preset), zones.get(new.preset)
        current = p.composition.safe_platform
        current = current.value if hasattr(current, "value") else str(current)
        if now and now in SafePlatform._value2member_map_ and (was is None or current == was):
            p.composition.safe_platform = SafePlatform(now)

    def output_dir(self, p: Project) -> Path:
        if p.export.output_dir:
            return Path(p.export.output_dir)
        return self.settings.export_dir() / (clean(p.name, 80) or p.id)

    # --- state ---------------------------------------------------------------------
    def _clips(self, project_id: str, only: list[str] | None = None) -> list[Any]:
        moments = self.moments.list(project_id).moments
        if only is not None:
            wanted = set(only)
            clips = [m for m in moments if m.id in wanted]
        else:
            clips = [m for m in moments if m.selected]
        return sorted(clips, key=lambda m: m.start)

    def _max_duration(self, s: ExportSettings) -> float | None:
        preset = preset_of(s)
        return preset.max_duration_s if preset else None

    @staticmethod
    def targets(s: ExportSettings) -> list[str | None]:
        """Platforms of one export: [None] = the settings as they are; 2+ = one file per platform preset."""
        known = {p.id for p in load_presets()}
        picked = list(dict.fromkeys(t for t in s.targets if t in known))
        return list(picked) if len(picked) >= 2 else [None]

    @staticmethod
    def target_settings(s: ExportSettings, target: str | None) -> ExportSettings:
        """The settings of one platform's file: the preset's format, the batch's quality / sound / names."""
        preset: ExportPreset | None = next((p for p in load_presets() if p.id == target), None) if target else None
        if preset is None:
            return s
        return s.model_copy(update={"preset": preset.id, "container": preset.container, "codec": preset.codec,
                                    "resolution": preset.resolution, "fps": preset.fps, "targets": []})

    @staticmethod
    def target_label(target: str | None) -> str:
        preset = next((p for p in load_presets() if p.id == target), None) if target else None
        return preset.name if preset else ""

    def target_dir(self, run: Run, target: str | None) -> Path:
        return run.output_dir / (clean(self.target_label(target), 40) or str(target)) if target else run.output_dir

    def _fresh_jobs(self, project_id: str, s: ExportSettings, only: list[str] | None = None,
                    keys: set[str] | None = None) -> dict[str, ExportJob]:
        targets = self.targets(s)
        limits = {t: self._max_duration(self.target_settings(s, t)) for t in targets}
        jobs: dict[str, ExportJob] = {}
        for i, m in enumerate(self._clips(project_id, only), start=1):
            dur = round(self.editor.context(project_id, m.id).tmap.duration, 2)
            for t in targets:
                key = job_key(m.id, t)
                if keys is not None and key not in keys:
                    continue
                limit = limits[t]
                jobs[key] = ExportJob(moment_id=m.id, target=t, index=i, title=m.title, duration=dur,
                                      too_long=bool(limit and dur > limit), max_duration_s=limit)
        return jobs

    def _state_path(self, p: Project) -> Path:
        return Path(p.dir) / STATE_FILE

    def _persist(self, run: Run) -> None:
        p = self.store.load(run.project_id)
        write_json_atomic(self._state_path(p), {"jobs": [j.model_dump(mode="json") for j in run.jobs.values()]})

    def _saved_jobs(self, p: Project) -> dict[str, dict[str, Any]]:
        saved = self._state_path(p)
        if not saved.is_file():
            return {}
        try:
            jobs = json.loads(saved.read_text(encoding="utf-8")).get("jobs", [])
            return {j.get("key") or job_key(j["moment_id"], j.get("target")): j for j in jobs}
        except (OSError, ValueError, KeyError, TypeError) as exc:
            log.warning("export state of %s unreadable: %s", p.id, exc)
            return {}

    @staticmethod
    def _done_file(o: dict[str, Any] | None) -> bool:
        return bool(o and o.get("status") == "done" and o.get("file") and Path(o["file"]).is_file())

    def state(self, project_id: str) -> ExportState:
        p = self.store.load(project_id)
        run = self._runs.get(project_id)
        task = self.tasks.get(run.task_id) if run and run.task_id else None
        active = bool(task and task.status in ("queued", "running"))
        interrupted = False
        if run is not None and (active or run.jobs):
            jobs = sorted(run.jobs.values(), key=lambda j: j.index)
        else:
            jobs = list(self._fresh_jobs(project_id, p.export).values())
            old = self._saved_jobs(p)  # last results survive a restart (only files that still exist)
            for j in jobs:
                o = old.get(j.key)
                if self._done_file(o):
                    j.status, j.file, j.progress = "done", o["file"], 1.0
                    j.encoder, j.loudness_lufs = o.get("encoder"), o.get("loudness_lufs")
                    j.seconds, j.speed = o.get("seconds"), o.get("speed")
                elif o and o.get("status") in UNFINISHED:
                    interrupted = True  # written as queued/running, never finished: the app was closed
        return ExportState(project_id=project_id, settings=p.export, output_dir=str(self.output_dir(p)),
                           task_id=run.task_id if run else None, running=active, paused=governor.paused,
                           interrupted=interrupted and not active, jobs=jobs)

    # --- control -------------------------------------------------------------------
    def start(self, project_id: str, moment_ids: list[str] | None = None, keys: set[str] | None = None) -> ExportState:
        run = self._runs.get(project_id)
        if run and run.task_id:
            task = self.tasks.get(run.task_id)
            if task and task.status in ("queued", "running"):
                raise EngineError("export_running", "Export of this project is already running", 409)
        p = self.store.load(project_id)
        s = p.export
        jobs = self._fresh_jobs(project_id, s, moment_ids, keys)
        if not jobs:
            raise EngineError("no_clips", "No clips selected for export", 400)
        out = self.output_dir(p)
        out.mkdir(parents=True, exist_ok=True)
        need = int(sum(size_estimate_bytes(self.target_settings(s, j.target), j.duration) for j in jobs.values()) * 1.2)
        ensure_free_space(out, need)
        run = Run(project_id=project_id, settings=s, output_dir=out, jobs=jobs, pending=deque(jobs))
        self._runs[project_id] = run
        info = self.tasks.submit("export", lambda progress: self._batch(run, progress), ref=project_id)
        run.task_id = info.id
        self._persist(run)  # on disk from the start: a crash before the first clip is still resumable
        if self.composition.sections is not None:  # fast mode: every clip's piece downloads while others render
            ranges = [(m.start, m.end) for m in self._clips(project_id, moment_ids)]
            self.composition.sections.request(project_id, ranges)
        return self.state(project_id)

    def resume(self, project_id: str) -> ExportState:
        """Continue an export cut off by closing the app: only the unfinished clips, same numbers in names."""
        p = self.store.load(project_id)
        saved = self._saved_jobs(p)
        unfinished = {key: o["moment_id"] for key, o in saved.items() if o.get("status") in UNFINISHED}
        existing = {m.id for m in self._clips(project_id, list(set(unfinished.values())))}  # deleted clips are skipped
        todo = [key for key, mid in unfinished.items() if mid in existing]
        if not todo:
            raise EngineError("no_clips", "Nothing left to export", 400)
        out = self.output_dir(p)
        for ext in ("mp4", "mov", "webm", "srt", "txt"):  # half-written clips / subtitles of the killed run (any platform folder)
            for part in [*out.glob(f"*.part.{ext}"), *out.glob(f"*/*.part.{ext}")]:
                try:
                    part.unlink()
                except OSError as exc:
                    log.warning("cannot remove %s: %s", part, exc)
        self.start(project_id, list(set(unfinished[k] for k in todo)), set(todo))
        run = self._runs[project_id]
        for key, job in run.jobs.items():
            if key in saved and isinstance(saved[key].get("index"), int):
                job.index = saved[key]["index"]
        for key, o in saved.items():
            if key not in run.jobs and self._done_file(o):
                run.jobs[key] = ExportJob.model_validate(o)
        self._persist(run)
        log.info("resumed export of %s: %d clip(s) left", project_id, len(todo))
        return self.state(project_id)

    def cancel_job(self, project_id: str, key: str) -> ExportState:
        """`key` = queue id: the moment id, or <moment>@<platform> when exporting to several platforms."""
        run = self._runs.get(project_id)
        job = run.jobs.get(key) if run else None
        if run is None or job is None:
            raise EngineError("moment_not_found", f"Clip {key} is not in the export queue", 404)
        if job.status == "queued":
            job.status = "cancelled"
        elif job.status == "running" and key in run.handles:
            run.handles[key].cancel()
        return self.state(project_id)

    def retry_job(self, project_id: str, key: str) -> ExportState:
        run = self._runs.get(project_id)
        task = self.tasks.get(run.task_id) if run and run.task_id else None
        if run is not None and task and task.status in ("queued", "running") and key in run.jobs:
            job = run.jobs[key]
            if job.status in ("failed", "cancelled"):
                run.jobs[key] = job.model_copy(update={"status": "queued", "progress": 0.0, "error": None,
                                                             "error_code": None, "eta_s": None, "fell_back": False,
                                                             "seconds": None, "speed": None})
                run.pending.append(key)
            return self.state(project_id)
        # no live batch: keep the finished clips' results, export just this one
        moment_id = run.jobs[key].moment_id if run and key in run.jobs else key.split("@", 1)[0]
        keep = {k: v for k, v in run.jobs.items() if k != key} if run else {}
        state = self.start(project_id, [moment_id], {key})
        new_run = self._runs[project_id]
        index = (run.jobs[key].index if run and key in run.jobs else None)
        if index and key in new_run.jobs:
            new_run.jobs[key].index = index
        new_run.jobs = {**keep, **new_run.jobs}
        return state

    # --- batch ---------------------------------------------------------------------
    def _items(self, run: Run) -> list[TaskItem]:
        return [TaskItem(id=j.key, status=j.status, progress=round(j.progress, 3), eta_s=j.eta_s, detail=j.encoder)
                for j in sorted(run.jobs.values(), key=lambda j: j.index)]

    def _push(self, run: Run, progress: ProgressFn) -> None:
        jobs = list(run.jobs.values())
        total = sum(j.duration for j in jobs) or 1.0
        done = sum(j.duration * (1.0 if j.status in ("done", "failed", "cancelled") else j.progress) for j in jobs)
        running = [j for j in jobs if j.status == "running"]
        stage = running[0].key if running else None
        etas = [j.eta_s for j in running if j.eta_s is not None]
        progress(done / total, stage=stage, eta_s=max(etas) if etas else None, items=self._items(run))

    async def _batch(self, run: Run, progress: ProgressFn) -> None:
        self._push(run, progress)
        try:
            while run.pending or run.handles:
                limit = self.settings.current.parallel_exports
                while run.pending and len(run.handles) < limit and not governor.paused:
                    mid = run.pending.popleft()
                    if run.jobs[mid].status != "queued":
                        continue
                    run.handles[mid] = asyncio.create_task(self._one(run, mid, progress))
                if run.handles:
                    done, _ = await asyncio.wait(list(run.handles.values()), timeout=0.5,
                                                 return_when=asyncio.FIRST_COMPLETED)
                    for mid in [m for m, h in run.handles.items() if h in done]:
                        run.handles.pop(mid, None)
                else:
                    await asyncio.sleep(0.3)  # paused with clips waiting
                self._push(run, progress)
        except asyncio.CancelledError:
            for h in run.handles.values():
                h.cancel()
            await asyncio.gather(*run.handles.values(), return_exceptions=True)
            run.handles.clear()
            for j in run.jobs.values():
                if j.status in ("queued", "running"):
                    j.status = "cancelled"
            self._finish(run)
            raise
        self._finish(run)
        self._push(run, progress)
        failed = [j for j in run.jobs.values() if j.status == "failed"]
        if failed and len(failed) == len(run.jobs):
            raise EngineError(failed[0].error_code or "export_failed", failed[0].error or "Export failed", 500)

    def _finish(self, run: Run) -> None:
        try:
            self._persist(run)
            report = {
                "project": run.project_id, "finished_at": time.strftime("%Y-%m-%d %H:%M:%S"),
                "settings": run.settings.model_dump(mode="json"),
                "clips": [j.model_dump(mode="json") for j in sorted(run.jobs.values(), key=lambda j: j.index)],
            }
            write_json_atomic(run.output_dir / "report.json", report)
        except OSError as exc:
            log.warning("export report not written: %s", exc)

    async def _one(self, run: Run, key: str, progress: ProgressFn) -> None:
        job = run.jobs[key]
        mid = job.moment_id
        job.status, job.progress, job.eta_s, job.error = "running", 0.0, None, None
        run.started[key] = time.monotonic()
        self._push(run, progress)
        s = self.target_settings(run.settings, job.target)
        ext = s.container
        folder = self.target_dir(run, job.target)
        name = render_name(s.name_template, index=job.index, title=job.title, category=self._category(run, mid),
                           project=self.store.load(run.project_id).name, ext=ext,
                           platform=self.target_label(job.target or s.preset))
        dst = unique_path(folder, name, run.taken if folder == run.output_dir else run.taken_in(folder))
        try:
            folder.mkdir(parents=True, exist_ok=True)
            await self.composition.ensure_video(run.project_id, mid)  # fast mode: the clip's piece first
            view = await self.composition.view(run.project_id, mid)
            await run_in_thread(lambda cancel: self._render(run, job, view, dst, cancel, s))
            if s.srt:
                job.srt_file = self._write_srt(run.project_id, view, dst)
            if s.captions and self.posts is not None:
                try:
                    job.caption_file = self.posts.write_txt(run.project_id, mid, job.target or s.preset, dst)
                except (EngineError, OSError) as exc:  # the clip itself is fine: no caption file only
                    log.warning("caption file for %s not written: %s", mid, exc)
            job.status, job.progress, job.eta_s, job.file = "done", 1.0, None, str(dst)
            job.seconds = round(time.monotonic() - run.started[key], 1)
            job.speed = round(job.duration / job.seconds, 2) if job.seconds > 0 else None
            log.info("exported %s -> %s (%s, %.1fs, x%s)", mid, dst, job.encoder, job.seconds, job.speed)
        except asyncio.CancelledError:
            job.status, job.eta_s = "cancelled", None
        except EngineError as exc:
            job.status, job.error, job.error_code, job.eta_s = "failed", exc.message, exc.code, None
            log.warning("export %s failed: %s", mid, exc.message)
        except Exception as exc:  # noqa: BLE001 - one broken clip must not stop the batch
            job.status, job.error, job.error_code, job.eta_s = "failed", str(exc) or type(exc).__name__, "internal", None
            log.exception("export %s failed", mid)
        finally:
            if job.status != "done":  # the name is free again
                (run.taken if folder == run.output_dir else run.taken_in(folder)).discard(dst.name.lower())
            self._persist(run)
            self._push(run, progress)

    def _write_srt(self, project_id: str, view: Any, dst: Path) -> str | None:
        """<clip>.srt next to the clip (same name); nothing when the clip has no phrases."""
        text = self.editor.srt_for(project_id, view)
        if not text.strip():
            return None
        out = dst.with_suffix(".srt")
        tmp = out.with_name(out.stem + ".part.srt")
        tmp.write_text(text, encoding="utf-8")
        tmp.replace(out)
        return str(out)

    def _category(self, run: Run, mid: str) -> str:
        m = next((x for x in self.moments.list(run.project_id).moments if x.id == mid), None)
        return str(m.category.value if hasattr(m.category, "value") else m.category) if m else ""

    def _render(self, run: Run, job: ExportJob, view: Any, dst: Path, cancel: threading.Event,
                s: ExportSettings | None = None) -> None:
        s = s or run.settings
        need = (1_500 if s.resolution == "4k" else 600) * 2**20
        governor.wait_for_memory(need, cancel)
        governor.wait_if_paused(cancel)
        spec: RenderSpec = self.composition.spec(run.project_id, view, cancel, None)
        started = time.monotonic()

        def report(share_from: float, share: float):
            def cb(v: float) -> None:
                job.progress = min(share_from + share * v, 0.999)
                elapsed = time.monotonic() - started
                if job.progress > 0.03:
                    job.eta_s = round(elapsed / job.progress * (1 - job.progress), 1)
            return cb

        audio_filter = None
        render_share = 1.0
        if s.loudnorm and (spec.has_audio or spec.music is not None):
            target = loudness_target()
            measured = loudness.measure(spec, target, cancel)
            job.loudness_lufs = round(measured["input_i"], 1) if measured["input_i"] > -70 else None
            audio_filter = loudness.second_pass_filter(measured, target)
            job.progress, render_share = 0.05, 0.95
        codec = codec_for(s)
        st = self.settings.current
        enc = encoders.select(codec, st.encoder, st.gpu)
        threads = governor.threads() if governor.limited() else None
        progress_at_fail = 0.0

        def go(e: encoders.Encoder) -> None:
            nonlocal progress_at_fail
            job.encoder = e.label
            args, dur, _ = export_args(spec, s, e, part_path(dst), threads=threads, audio_filter=audio_filter)
            cb = report(1 - render_share, render_share)

            def track(v: float) -> None:
                nonlocal progress_at_fail
                progress_at_fail = v
                cb(v)
            run_clip(args, dur, dst, cancel, track)

        try:
            go(enc)
        except EngineError as exc:
            # fall back only when the hardware encoder failed to start (init errors), not when a
            # running encode was killed or broke later: that is a real error of this clip
            early = progress_at_fail < 0.03
            if not enc.hardware or exc.code != "ffmpeg_failed" or cancel.is_set() or not early:
                raise
            log.warning("%s failed on %s, retrying on the CPU: %s", enc.id, job.moment_id, exc.message[-300:])
            job.fell_back = True
            go(encoders.cpu_encoder(codec))
        try:
            job.size_bytes = dst.stat().st_size
        except OSError:
            pass

    # --- all projects ------------------------------------------------------------
    def approved(self) -> ApprovedSummary:
        """Selected clips of every ready project, and how many files each still needs."""
        projects: list[ApprovedProject] = []
        for p in self.store.list():
            if p.status != ProjectStatus.ready:
                continue
            try:
                st = self.state(p.id)
            except EngineError as exc:  # not analysed yet / broken analysis: nothing to export
                log.debug("approved: %s skipped (%s)", p.id, exc.code)
                continue
            clips = len({j.moment_id for j in st.jobs})
            if not clips:
                continue
            pending = sum(1 for j in st.jobs if j.status != "done")
            status = "running" if st.running else ("done" if pending == 0 else "pending")
            projects.append(ApprovedProject(project_id=p.id, name=p.name, clips=clips, pending=pending, status=status,
                                            task_id=st.task_id if st.running else None))
        return ApprovedSummary(projects=projects, clips=sum(x.clips for x in projects),
                               pending=sum(x.pending for x in projects))

    def export_all(self, targets: list[str] | None = None) -> ApprovedSummary:
        """One export task per project that still has unexported selected clips (the export lane runs them in turn)."""
        if targets:
            for item in self.approved().projects:
                if item.status == "running":
                    continue
                s = self.store.load(item.project_id).export.model_copy(update={"targets": list(dict.fromkeys(targets))})
                if len(s.targets) == 1:
                    s = self.target_settings(s, s.targets[0])
                self.put_settings(item.project_id, s)
        summary = self.approved()
        for item in summary.projects:
            if item.status != "pending":
                continue
            try:
                keys = {j.key for j in self.state(item.project_id).jobs if j.status != "done"}
                started = self.start(item.project_id, None, keys)
                item.status, item.task_id = "started", started.task_id
            except EngineError as exc:
                item.status, item.error_code = "failed", exc.code
                log.warning("export all: %s not started: %s", item.project_id, exc.message)
        return summary

    def fit(self, project_id: str, moment_id: str, max_s: float) -> ExportState:
        """Move the clip's end so its output fits max_s, in a pause between words (cuts are respected)."""
        ctx = self.editor.context(project_id, moment_id)
        if ctx.tmap.duration <= max_s:
            return self.state(project_id)
        limit = ctx.tmap.to_src(max(1.0, max_s - 0.1))
        words = words_between(self.editor._transcript(ctx.p), ctx.start, ctx.end)
        end = round(fit_end(words, ctx.start, limit), 2)
        self.moments.patch(project_id, moment_id, MomentPatch(end=end))
        log.info("fit %s/%s to %.0fs: end %.2f -> %.2f", project_id, moment_id, max_s, ctx.end, end)
        return self.state(project_id)

    def task(self, project_id: str) -> TaskInfo | None:
        run = self._runs.get(project_id)
        return self.tasks.get(run.task_id) if run and run.task_id else None
