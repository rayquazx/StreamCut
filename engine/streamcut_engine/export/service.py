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
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any

from ..analysis.cache import write_json_atomic
from ..analysis.config import load_yaml
from ..analysis.moments import MomentService
from ..composition.render import RenderSpec, even, render_clip
from ..composition.service import CompositionService
from ..editor.service import EditorService
from ..errors import EngineError
from ..media import encoders
from ..projects import ProjectStore
from ..resources import governor
from ..schemas import ExportJob, ExportPreset, ExportSettings, ExportState, Project, TaskInfo
from ..schemas.export import TaskItem
from ..settings import SettingsStore
from ..storage import ensure_free_space
from ..tasks import ProgressFn, TaskManager, run_in_thread
from . import loudness
from .naming import clean, render_name, unique_path

log = logging.getLogger(__name__)

STATE_FILE = "export.json"
PRESETS_FILE = "export_presets.yaml"


def load_presets() -> list[ExportPreset]:
    return [ExportPreset(**p) for p in load_yaml(PRESETS_FILE).get("presets") or []]


def loudness_target() -> dict[str, float]:
    t = load_yaml(PRESETS_FILE).get("loudness") or {}
    return {"integrated": float(t.get("integrated", -14)), "true_peak": float(t.get("true_peak", -1)),
            "lra": float(t.get("lra", 11))}


def codec_for(s: ExportSettings) -> str:
    if s.container == "webm":
        return "vp9"
    if s.container == "mp4" and s.codec == "prores":
        return "h264"
    if s.container == "mov" and s.codec == "hevc":
        return "hevc"
    return s.codec


def out_size(frame_w: int, frame_h: int, resolution: str) -> tuple[int, int]:
    short = 2160 if resolution == "4k" else 1080
    k = short / min(frame_w, frame_h)
    return even(frame_w * k), even(frame_h * k)


def kbps_estimate(s: ExportSettings) -> int:
    base = 28_000 if s.resolution == "4k" else 8_000
    if s.fps == 60:
        base = int(base * 1.5)
    if codec_for(s) == "prores":
        base *= 12
    return base + 192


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

    # --- settings ------------------------------------------------------------------
    def get_settings(self, project_id: str) -> ExportSettings:
        return self.store.load(project_id).export

    def put_settings(self, project_id: str, s: ExportSettings) -> ExportSettings:
        with self._lock:
            p = self.store.load(project_id)
            p.export = s
            self.store.save(p)
        return s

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
        preset = next((x for x in load_presets() if x.id == s.preset), None)
        return preset.max_duration_s if preset else None

    def _fresh_jobs(self, project_id: str, s: ExportSettings, only: list[str] | None = None) -> dict[str, ExportJob]:
        limit = self._max_duration(s)
        jobs: dict[str, ExportJob] = {}
        for i, m in enumerate(self._clips(project_id, only), start=1):
            dur = round(self.editor.context(project_id, m.id).tmap.duration, 2)
            jobs[m.id] = ExportJob(moment_id=m.id, index=i, title=m.title, duration=dur,
                                   too_long=bool(limit and dur > limit))
        return jobs

    def _state_path(self, p: Project) -> Path:
        return Path(p.dir) / STATE_FILE

    def _persist(self, run: Run) -> None:
        p = self.store.load(run.project_id)
        write_json_atomic(self._state_path(p), {"jobs": [j.model_dump(mode="json") for j in run.jobs.values()]})

    def state(self, project_id: str) -> ExportState:
        p = self.store.load(project_id)
        run = self._runs.get(project_id)
        task = self.tasks.get(run.task_id) if run and run.task_id else None
        active = bool(task and task.status in ("queued", "running"))
        if run is not None and (active or run.jobs):
            jobs = sorted(run.jobs.values(), key=lambda j: j.index)
        else:
            jobs = list(self._fresh_jobs(project_id, p.export).values())
            saved = self._state_path(p)
            if saved.is_file():  # last results survive a restart (only files that still exist)
                old = {j["moment_id"]: j for j in json.loads(saved.read_text(encoding="utf-8")).get("jobs", [])}
                for j in jobs:
                    o = old.get(j.moment_id)
                    if o and o.get("status") == "done" and o.get("file") and Path(o["file"]).is_file():
                        j.status, j.file, j.progress = "done", o["file"], 1.0
                        j.encoder, j.loudness_lufs = o.get("encoder"), o.get("loudness_lufs")
        return ExportState(project_id=project_id, settings=p.export, output_dir=str(self.output_dir(p)),
                           task_id=run.task_id if run else None, running=active, paused=governor.paused, jobs=jobs)

    # --- control -------------------------------------------------------------------
    def start(self, project_id: str, moment_ids: list[str] | None = None) -> ExportState:
        run = self._runs.get(project_id)
        if run and run.task_id:
            task = self.tasks.get(run.task_id)
            if task and task.status in ("queued", "running"):
                raise EngineError("export_running", "Export of this project is already running", 409)
        p = self.store.load(project_id)
        s = p.export
        jobs = self._fresh_jobs(project_id, s, moment_ids)
        if not jobs:
            raise EngineError("no_clips", "No clips selected for export", 400)
        out = self.output_dir(p)
        out.mkdir(parents=True, exist_ok=True)
        need = int(sum(j.duration for j in jobs.values()) * kbps_estimate(s) * 1000 / 8 * 1.2)
        ensure_free_space(out, need)
        run = Run(project_id=project_id, settings=s, output_dir=out, jobs=jobs, pending=deque(jobs))
        self._runs[project_id] = run
        info = self.tasks.submit("export", lambda progress: self._batch(run, progress), ref=project_id)
        run.task_id = info.id
        return self.state(project_id)

    def cancel_job(self, project_id: str, moment_id: str) -> ExportState:
        run = self._runs.get(project_id)
        job = run.jobs.get(moment_id) if run else None
        if run is None or job is None:
            raise EngineError("moment_not_found", f"Clip {moment_id} is not in the export queue", 404)
        if job.status == "queued":
            job.status = "cancelled"
        elif job.status == "running" and moment_id in run.handles:
            run.handles[moment_id].cancel()
        return self.state(project_id)

    def retry_job(self, project_id: str, moment_id: str) -> ExportState:
        run = self._runs.get(project_id)
        task = self.tasks.get(run.task_id) if run and run.task_id else None
        if run is not None and task and task.status in ("queued", "running") and moment_id in run.jobs:
            job = run.jobs[moment_id]
            if job.status in ("failed", "cancelled"):
                run.jobs[moment_id] = job.model_copy(update={"status": "queued", "progress": 0.0, "error": None,
                                                             "error_code": None, "eta_s": None, "fell_back": False})
                run.pending.append(moment_id)
            return self.state(project_id)
        # no live batch: keep the finished clips' results, export just this one
        keep = {k: v for k, v in run.jobs.items() if k != moment_id} if run else {}
        state = self.start(project_id, [moment_id])
        new_run = self._runs[project_id]
        index = (run.jobs[moment_id].index if run and moment_id in run.jobs else None)
        if index:
            new_run.jobs[moment_id].index = index
        new_run.jobs = {**keep, **new_run.jobs}
        return state

    # --- batch ---------------------------------------------------------------------
    def _items(self, run: Run) -> list[TaskItem]:
        return [TaskItem(id=j.moment_id, status=j.status, progress=round(j.progress, 3), eta_s=j.eta_s, detail=j.encoder)
                for j in sorted(run.jobs.values(), key=lambda j: j.index)]

    def _push(self, run: Run, progress: ProgressFn) -> None:
        jobs = list(run.jobs.values())
        total = sum(j.duration for j in jobs) or 1.0
        done = sum(j.duration * (1.0 if j.status in ("done", "failed", "cancelled") else j.progress) for j in jobs)
        running = [j for j in jobs if j.status == "running"]
        stage = running[0].moment_id if running else None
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

    async def _one(self, run: Run, mid: str, progress: ProgressFn) -> None:
        job = run.jobs[mid]
        job.status, job.progress, job.eta_s, job.error = "running", 0.0, None, None
        run.started[mid] = time.monotonic()
        self._push(run, progress)
        s = run.settings
        ext = s.container
        name = render_name(s.name_template, index=job.index, title=job.title, category=self._category(run, mid),
                           project=self.store.load(run.project_id).name, ext=ext)
        dst = unique_path(run.output_dir, name, run.taken)
        try:
            view = await self.composition.view(run.project_id, mid)
            await run_in_thread(lambda cancel: self._render(run, job, view, dst, cancel))
            job.status, job.progress, job.eta_s, job.file = "done", 1.0, None, str(dst)
            log.info("exported %s -> %s (%s)", mid, dst, job.encoder)
        except asyncio.CancelledError:
            job.status, job.eta_s = "cancelled", None
        except EngineError as exc:
            job.status, job.error, job.error_code, job.eta_s = "failed", exc.message, exc.code, None
            log.warning("export %s failed: %s", mid, exc.message)
        except Exception as exc:  # noqa: BLE001 - one broken clip must not stop the batch
            job.status, job.error, job.error_code, job.eta_s = "failed", str(exc) or type(exc).__name__, "internal", None
            log.exception("export %s failed", mid)
        finally:
            if job.status != "done":
                run.taken.discard(dst.name.lower())  # the name is free again
            self._persist(run)
            self._push(run, progress)

    def _category(self, run: Run, mid: str) -> str:
        m = next((x for x in self.moments.list(run.project_id).moments if x.id == mid), None)
        return str(m.category.value if hasattr(m.category, "value") else m.category) if m else ""

    def _render(self, run: Run, job: ExportJob, view: Any, dst: Path, cancel: threading.Event) -> None:
        s = run.settings
        need = (1_500 if s.resolution == "4k" else 600) * 2**20
        governor.wait_for_memory(need, cancel)
        governor.wait_if_paused(cancel)
        spec: RenderSpec = self.composition.spec(run.project_id, view, cancel, None)
        w, h = out_size(spec.out_w, spec.out_h, s.resolution)
        spec = replace(spec, out_w=w, out_h=h)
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
        if s.loudnorm and spec.has_audio:
            target = loudness_target()
            measured = loudness.measure(spec, target, cancel)
            job.loudness_lufs = round(measured["input_i"], 1) if measured["input_i"] > -70 else None
            audio_filter = loudness.second_pass_filter(measured, target)
            job.progress, render_share = 0.05, 0.95
        codec = codec_for(s)
        enc = encoders.select(codec, self.settings.current.encoder)
        threads = governor.threads() if governor.limited() else None
        audio_args = ["-c:a", "libopus", "-b:a", "160k", "-ar", "48000"] if s.container == "webm" else \
            ["-c:a", "aac", "-b:a", "192k", "-ar", "48000"]
        cargs = [] if s.container == "webm" else ["-movflags", "+faststart"]

        def go(e: encoders.Encoder) -> None:
            job.encoder = e.label
            render_clip(spec, dst, cancel, video_args=encoders.video_args(e, height=max(w, h), fps=s.fps, quality=s.quality,
                                                                          threads=threads),
                        audio_args=audio_args, audio_filter=audio_filter, fps=s.fps, container_args=cargs,
                        on_progress=report(1 - render_share, render_share))

        try:
            go(enc)
        except EngineError as exc:
            if not enc.hardware or exc.code != "ffmpeg_failed" or cancel.is_set():
                raise
            log.warning("%s failed on %s, retrying on the CPU: %s", enc.id, job.moment_id, exc.message[-300:])
            job.fell_back = True
            go(encoders.cpu_encoder(codec))

    def task(self, project_id: str) -> TaskInfo | None:
        run = self._runs.get(project_id)
        return self.tasks.get(run.task_id) if run and run.task_id else None
