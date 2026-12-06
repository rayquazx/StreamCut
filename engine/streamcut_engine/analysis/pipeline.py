"""Analysis pipeline: cached, resumable steps run as one background task.

    models -> (transcribe -> text | audio | chat) -> timeline -> classify -> scoring

transcribe, audio and chat run at the same time (text waits for the transcript).

Each step writes analysis/<step>.json with a fingerprint of everything it
depends on; unchanged steps are skipped. Transcription additionally resumes
inside the step (chunk by chunk). Project status is updated by re-reading
project.json before every write, so concurrent edits are not lost.
"""

from __future__ import annotations

import asyncio
import json
import logging
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from ..errors import EngineError
from ..models import ensure_model, is_installed, model_path
from ..projects import ProjectStore
from ..resources.metrics import PeakRss
from ..schemas import (
    AnalysisPerf,
    AnalysisState,
    AnalysisStatus,
    AnalysisStep,
    Project,
    ProjectAnalysis,
    ProjectError,
    ProjectStatus,
    StepPerf,
    TaskInfo,
    TaskTransfer,
    WhisperModelName,
)
from ..tasks import ProgressFn, TaskManager, ThreadProgress, run_in_thread
from . import wav
from ..signals.audio import EventDetector, analyze_audio
from .cache import SharedResults, StepStore, content_sig, file_sig, fingerprint
from ..signals.chat_signals import analyze_chat
from ..detect.llm_detector import CLASSIFY_VERSION, run_classify
from ..detect.moments import MomentService, read_scoring, run_scoring, scoring_fingerprint
from ..detect.prompt import PROMPT_VERSION
from ..detect.scoring import merge_weights
from ..llm import JsonClient
from .config import emotes_hash, lexicons_hash, load_contextual_emotes, load_emotes, load_yaml, merged_lexicons, stable_hash
from ..signals.sentiment import SentimentModel
from ..signals.text import analyze_text
from .timeline import build_timeline
from ..transcribe import PARTIAL_FILE, Transcriber, run_transcription

log = logging.getLogger(__name__)

STEPS = ["transcribe", "audio", "text", "chat", "timeline", "classify", "scoring"]
UPSTREAM = {
    "text": ["transcribe"], "timeline": ["audio", "text", "chat"], "classify": ["timeline", "transcribe", "chat"],
    "scoring": ["timeline", "transcribe", "chat", "classify"],
}
WEIGHTS = {
    "models": 0.08, "transcribe": 0.68, "audio": 0.08, "text": 0.05, "chat": 0.02, "timeline": 0.01, "classify": 0.06,
    "scoring": 0.02,
}
VERSIONS = {"transcribe": 1, "audio": 1, "text": 1, "chat": 2, "timeline": 1}


@dataclass
class AnalysisEngines:
    """Factories for the ML pieces (replaced by fakes in tests)."""

    transcriber: Callable[[str, dict[str, Any]], Transcriber]
    events: Callable[[], EventDetector | None]
    sentiment: Callable[[], SentimentModel | None]
    required_models: Callable[[list[str], str, dict[str, Any]], list[str]]


def default_engines() -> AnalysisEngines:
    def transcriber(model: str, cfg: dict[str, Any]) -> Transcriber:
        from ..transcribe import WhisperTranscriber

        return WhisperTranscriber(model_path(f"whisper-{model}"), cfg)

    def events() -> EventDetector:
        from ..signals.yamnet import YamNet

        folder = model_path("yamnet")
        return YamNet(folder / "yamnet.onnx", folder / "labels.txt")

    def sentiment() -> SentimentModel:
        from ..signals.sentiment import OnnxSentiment

        return OnnxSentiment(model_path("sentiment"))

    def required(pending: list[str], model: str, cfg: dict[str, Any]) -> list[str]:
        need = []
        if "transcribe" in pending:
            need.append(f"whisper-{model}")
        if "audio" in pending:
            need.append("yamnet")
        if "text" in pending and cfg.get("text", {}).get("sentiment", True):
            need.append("sentiment")
        return [m for m in need if not is_installed(m)]

    return AnalysisEngines(transcriber, events, sentiment, required)


@dataclass
class _Perf:
    """Collected while the job runs: wall time, device and speed of every step that ran."""

    started: float = field(default_factory=time.monotonic)
    media_s: float = 0.0
    model: str | None = None
    batch_size: int | None = None
    timings: dict[str, float] = field(default_factory=dict)
    devices: dict[str, str] = field(default_factory=dict)
    rss: PeakRss | None = None

    def result(self) -> AnalysisPerf | None:
        peak = self.rss.stop() if self.rss is not None else None
        if not self.timings:
            return None
        steps = {}
        for name, sec in self.timings.items():
            rtf = round(self.media_s / sec, 1) if sec > 0 and self.media_s and name != "models" else None
            steps[name] = StepPerf(seconds=sec, device=self.devices.get(name, "cpu"), rtf=rtf)
        return AnalysisPerf(media_s=round(self.media_s, 1), total_s=round(time.monotonic() - self.started, 1),
                            peak_rss_mb=peak, model=self.model, batch_size=self.batch_size, steps=steps)


class _Tracker:
    """Maps the progress of steps (several may run at once) onto one 0..1 bar with an overall ETA.

    The reported stage is the earliest running step in plan order, so it only moves forward
    (transcribe while audio and chat run beside it, then whatever is still running).
    """

    def __init__(self, progress: ThreadProgress, plan: list[str]) -> None:
        self.progress = progress
        total = sum(WEIGHTS[s] for s in plan) or 1.0
        self.weights = {s: WEIGHTS[s] / total for s in plan}
        self.plan = plan
        self.frac = {s: 0.0 for s in plan}
        self.started: dict[str, float] = {}  # running steps -> start time
        self.etas: dict[str, float | None] = {}
        self.lock = threading.Lock()

    def start(self, *names: str) -> None:
        with self.lock:
            now = time.monotonic()
            for name in names:
                self.started.setdefault(name, now)
        self._push(force=True)

    def finish(self, name: str) -> None:
        with self.lock:
            self.frac[name] = 1.0
            self.started.pop(name, None)

    def updater(self, name: str) -> Callable[..., None]:
        def update(frac: float, eta: float | None = None, transfer: TaskTransfer | None = None) -> None:
            with self.lock:
                self.frac[name] = max(self.frac[name], min(max(frac, 0.0), 1.0))
                self.etas[name] = eta
            self._push(transfer=transfer)
        return update

    def _push(self, force: bool = False, transfer: TaskTransfer | None = None) -> None:
        with self.lock:
            value = sum(self.weights[s] * f for s, f in self.frac.items())
            running = [s for s in self.plan if s in self.started]
            stage = running[0] if running else None
            total_eta = None
            if stage is not None and stage != "models":
                frac, eta = self.frac[stage], self.etas.get(stage)
                elapsed = time.monotonic() - self.started[stage]
                if eta is None and frac > 0.02 and elapsed > 2:
                    eta = elapsed / frac * (1 - frac)
                if eta is not None:
                    w = self.weights[stage]
                    per_weight = (elapsed + eta) / w if w else 0
                    later = sum(self.weights[s] for s in self.plan
                                if s not in self.started and self.frac[s] == 0 and s != "models")
                    total_eta = eta + later * per_weight * 0.5  # later steps are much cheaper per weight
        self.progress(value, stage=stage, transfer=transfer, eta_s=total_eta, force=force)


class AnalysisService:
    def __init__(
        self,
        store: ProjectStore,
        tasks: TaskManager,
        moments: MomentService,
        engines_factory: Callable[[], AnalysisEngines] = default_engines,
    ) -> None:
        self.store = store
        self.tasks = tasks
        self.moments = moments
        self.engines_factory = engines_factory
        # Settings -> speech language (auto = detect among the configured languages)
        self.speech_language: Callable[[], str] = lambda: "auto"
        self.ai_device: Callable[[], str | None] = lambda: None  # Settings; None = analysis.yaml
        # The moment classifier (blocking probe, e.g. local Ollama); None = the rules decide
        self.classifier: Callable[[], JsonClient | None] = lambda: None
        # Few-shot corrections for a project's streamer (Step 6 of Phase 2)
        self.examples: Callable[[Project], list[dict[str, Any]]] = lambda p: []
        # The streamer profile: extra emotes per category, and the baseline update after an analysis
        self.profile_emotes: Callable[[Project], dict[str, list[str]]] = lambda p: {}
        self.on_analyzed: Callable[[Project, dict[str, Any]], None] = lambda p, columns: None

    def _emotes(self, p: Project) -> dict[str, set[str]]:
        emotes = load_emotes()
        for cat, words in self.profile_emotes(p).items():
            emotes.setdefault(cat, set()).update(words)
        return emotes

    def _cfg(self) -> dict[str, Any]:
        cfg = load_yaml("analysis.yaml")
        lang = self.speech_language()
        if lang in ("ru", "en"):
            cfg.setdefault("transcribe", {})["languages"] = [lang]
        device = self.ai_device()
        if device:  # not part of the transcript fingerprint: switching CPU/GPU keeps the cache
            cfg.setdefault("transcribe", {})["device"] = device
        return cfg

    # --- fingerprints --------------------------------------------------------
    def _fingerprints(self, p: Project, cfg: dict[str, Any], model: str, cache: StepStore,
                      sig: Callable[[Path | None], Any] = content_sig) -> dict[str, str]:
        """Downstream steps depend on the content of the actual upstream result files.
        sig=file_sig gives the fingerprints caches written before content signatures carry."""
        audio = self.store.resolve(p, p.paths.audio)
        chat = self.store.resolve(p, p.paths.chat)
        tcfg = {k: v for k, v in cfg.get("transcribe", {}).items() if k not in ("device", "cpu_threads", "model", "batch_size")}
        fps = {
            "transcribe": fingerprint(v=VERSIONS["transcribe"], cfg=tcfg, model=model, wav=sig(audio)),
            "audio": fingerprint(v=VERSIONS["audio"], cfg=cfg.get("audio", {}), wav=sig(audio)),
            "chat": fingerprint(
                v=VERSIONS["chat"], cfg=cfg.get("chat", {}), emotes=emotes_hash(), own=stable_hash(self.profile_emotes(p)),
                chat=sig(chat), wav=sig(audio),
            ),
        }
        fps["text"] = fingerprint(
            v=VERSIONS["text"], cfg=cfg.get("text", {}), lex=lexicons_hash(), transcript=sig(cache.path("transcribe"))
        )
        fps["timeline"] = fingerprint(
            v=VERSIONS["timeline"], parts=[sig(cache.path(s)) for s in UPSTREAM["timeline"]]
        )
        fps["classify"] = fingerprint(
            v=CLASSIFY_VERSION, prompt=PROMPT_VERSION, cand=stable_hash(load_yaml("candidates.yaml")),
            scoring=stable_hash(merge_weights(load_yaml("scoring.yaml"), p.scoring_overrides)),
            parts=[sig(cache.path(s)) for s in UPSTREAM["classify"]],
        )
        fps["scoring"] = scoring_fingerprint(p, cache, sig)
        return fps

    def _pending(self, p: Project, cfg: dict[str, Any], model: str, cache: StepStore) -> list[str]:
        fps = self._fingerprints(p, cfg, model, cache)
        legacy = self._fingerprints(p, cfg, model, cache, file_sig)  # caches from before content signatures
        pending: list[str] = []
        for step in STEPS:
            stored = cache.fingerprint_of(step)
            if stored not in (fps[step], legacy[step]) or any(u in pending for u in UPSTREAM.get(step, [])):
                pending.append(step)
        return pending

    def _model(self, p: Project, requested: WhisperModelName | None, cfg: dict[str, Any]) -> str:
        if requested is not None:
            return requested.value
        if p.analysis is not None:
            return p.analysis.model.value
        return str(cfg.get("transcribe", {}).get("model", "small"))

    # --- queries ---------------------------------------------------------------
    def status(self, project_id: str) -> AnalysisStatus:
        p = self.store.load(project_id)
        task = self.tasks.find_active(project_id)
        steps: list[AnalysisStep] = []
        if p.paths.audio:
            cfg = self._cfg()
            cache = StepStore(Path(p.dir))
            pending = self._pending(p, cfg, self._model(p, None, cfg), cache)
            steps = [AnalysisStep(name=s, done=s not in pending) for s in STEPS]
        return AnalysisStatus(project_id=p.id, analysis=p.analysis, steps=steps, task=task)

    # --- start ---------------------------------------------------------------
    def start(self, project_id: str, model: WhisperModelName | None = None, reclassify: bool = False) -> TaskInfo:
        p = self.store.load(project_id)
        if p.status != ProjectStatus.ready or not p.paths.audio:
            raise EngineError("source_not_ready", "Prepare the source first", 409)
        if self.tasks.find_active(project_id):
            raise EngineError("task_running", "This project is already being processed", 409)
        cfg = self._cfg()
        chosen = self._model(p, model, cfg)
        task = self.tasks.submit("analysis", self._job(project_id, chosen, reclassify), ref=project_id)
        p.analysis = ProjectAnalysis(
            status=AnalysisState.running, model=WhisperModelName(chosen), task_id=task.id,
            started_at=time.time(), language=p.analysis.language if p.analysis else None,
        )
        self.store.save(p)
        return task

    def _update(self, project_id: str, fn: Callable[[ProjectAnalysis], None]) -> None:
        p = self.store.load(project_id)
        if p.analysis is None:
            p.analysis = ProjectAnalysis(status=AnalysisState.running)
        fn(p.analysis)
        self.store.save(p)

    def _job(self, project_id: str, model: str, reclassify: bool = False):
        async def job(progress: ProgressFn) -> None:
            perf = _Perf(model=model, rss=PeakRss())
            try:
                language = await self._run(project_id, model, progress, perf, reclassify)
            except asyncio.CancelledError:
                self._update(project_id, lambda a: _finish(a, AnalysisState.cancelled, perf))
                raise
            except EngineError as exc:
                err = ProjectError(code=exc.code, message=exc.message)
                self._update(project_id, lambda a: _finish(a, AnalysisState.failed, perf, err))
                raise
            except Exception as exc:
                err = ProjectError(code="internal", message=str(exc) or exc.__class__.__name__)
                self._update(project_id, lambda a: _finish(a, AnalysisState.failed, perf, err))
                raise

            def done(a: ProjectAnalysis) -> None:
                _finish(a, AnalysisState.done, perf)
                a.language = language or a.language

            self._update(project_id, done)

        return job

    async def _run(self, project_id: str, model: str, progress: ProgressFn, perf: _Perf,
                   reclassify: bool = False) -> str | None:
        p = self.store.load(project_id)
        folder = Path(p.dir)
        wav_path = self.store.resolve(p, p.paths.audio)
        if wav_path is None or not wav_path.is_file():
            raise EngineError("file_not_found", "audio.wav is missing, re-run the source step", 404, params={"path": str(wav_path)})
        chat_path = self.store.resolve(p, p.paths.chat)
        cfg = self._cfg()
        cache = StepStore(folder)
        pending = self._pending(p, cfg, model, cache)
        client = await run_in_thread(lambda _c: self.classifier())
        if "classify" not in pending and client is not None and cache.path("classify").is_file():
            done = cache.load("classify")
            # a new model, retry the failed ones, or the editor asked (new corrections = new few-shot examples)
            if reclassify or done.get("model") != client.model or done.get("failures"):
                pending = [s for s in STEPS if s in pending or s in ("classify", "scoring")]

        def fp(step: str) -> str:  # fresh: upstream files may have just been rewritten
            return self._fingerprints(p, cfg, model, cache)[step]
        engines = self.engines_factory()
        downloads = engines.required_models(pending, model, cfg)
        plan = (["models"] if downloads else []) + pending
        tracker = _Tracker(ThreadProgress(progress), plan)
        perf.media_s = wav.duration_s(wav_path)
        n_seconds = max(1, int(-(-perf.media_s // 1)))
        language: str | None = None
        log.info("analysis %s: model=%s pending=%s downloads=%s", project_id, model, pending, downloads)

        up = {s: tracker.updater(s) for s in plan}
        shared = SharedResults(content_sig(wav_path))

        async def reuse(step: str, key: str) -> bool:
            """The same audio was analysed before (another project, re-import): copy the result."""
            if not await run_in_thread(lambda _c: shared.fetch(step, key, cache.path(step))):
                return False
            perf.timings[step], perf.devices[step] = 0.0, "cache"
            tracker.finish(step)
            return True

        async def timed(step: str, fn: Callable[[threading.Event], Any]) -> Any:
            tracker.start(step)
            started = time.monotonic()
            result = await run_in_thread(fn)
            perf.timings[step] = round(time.monotonic() - started, 1)
            tracker.finish(step)
            return result

        if downloads:
            def fetch(cancel: threading.Event) -> None:
                for i, mid in enumerate(downloads):
                    def cb(done: int, total: int | None, i: int = i) -> None:
                        frac = (i + (done / total if total else 0)) / len(downloads)
                        up["models"](frac, transfer=TaskTransfer(downloaded_bytes=done, total_bytes=total))
                    ensure_model(mid, cancel, cb)

            await timed("models", fetch)

        # transcribe -> text on one branch; audio and chat do not need the transcript and run beside it
        # (YAMNet takes 2 ONNX threads, chat is pure Python, so a CPU whisper keeps most of the cores)
        async def speech_branch() -> None:
            if "transcribe" in pending and not await reuse("transcribe", fp("transcribe")):
                def transcribe(cancel: threading.Event) -> None:
                    engine = engines.transcriber(model, cfg.get("transcribe", {}))
                    perf.devices["transcribe"] = getattr(engine, "device", "cpu")
                    result = run_transcription(
                        wav_path, cache.dir, engine, cfg.get("transcribe", {}), fp("transcribe"), cancel,
                        up["transcribe"],
                    )
                    perf.batch_size = getattr(engine, "batch_size", None)  # after: halved on out-of-memory
                    cache.save("transcribe", fp("transcribe"), {"model": model, **result})
                    (cache.dir / PARTIAL_FILE).unlink(missing_ok=True)

                await timed("transcribe", transcribe)
                shared.publish("transcribe", fp("transcribe"), cache.path("transcribe"))
            if "text" in pending:
                transcript = cache.load("transcribe")

                def text(cancel: threading.Event) -> None:
                    tcfg = cfg.get("text", {})
                    model_ = engines.sentiment() if tcfg.get("sentiment", True) else None
                    data = analyze_text(transcript, n_seconds, merged_lexicons(), tcfg, model_, cancel, up["text"])
                    cache.save("text", fp("text"), {"columns": data})

                await timed("text", text)

        async def audio_branch() -> None:
            if "audio" in pending and not await reuse("audio", fp("audio")):
                def audio(cancel: threading.Event) -> None:
                    data = analyze_audio(wav_path, cfg.get("audio", {}), engines.events(), cancel, up["audio"])
                    cache.save("audio", fp("audio"), {"columns": data})

                await timed("audio", audio)
                shared.publish("audio", fp("audio"), cache.path("audio"))

        async def chat_branch() -> None:
            if "chat" in pending:
                def chat(cancel: threading.Event) -> None:
                    raw = json.loads(chat_path.read_text(encoding="utf-8")) if chat_path and chat_path.is_file() else None
                    data = analyze_chat(raw, n_seconds, self._emotes(p), cfg.get("chat", {}), load_contextual_emotes())
                    cache.save("chat", fp("chat"), {"has_chat": raw is not None, "columns": data})

                await timed("chat", chat)

        tracker.start(*(st for st in ("transcribe", "audio", "chat") if st in pending))  # one moment: stage order holds
        await _all(speech_branch(), audio_branch(), chat_branch())
        transcript = cache.load("transcribe")
        language = transcript.get("language")

        if "timeline" in pending:
            def timeline(cancel: threading.Event) -> None:
                parts = [cache.load(s)["columns"] for s in ("audio", "text", "chat")]
                cache.save("timeline", fp("timeline"), build_timeline(n_seconds, *parts))

            await timed("timeline", timeline)

        # AI verdicts depend on the model and the streamer's corrections too: both are in the shared key
        classify_key = fingerprint(
            fp=fp("classify") if "classify" in pending else None, model=client.model if client is not None else "rules",
            examples=stable_hash(self.examples(p)),
        )
        if "classify" in pending and not reclassify and await reuse("classify", classify_key):
            pending = [s for s in pending if s != "classify"]
        if "classify" in pending:
            def classify(cancel: threading.Event) -> None:
                previous = cache.load("classify") if cache.path("classify").is_file() else None
                raw = json.loads(chat_path.read_text(encoding="utf-8")) if chat_path and chat_path.is_file() else None
                fresh = self.store.load(project_id)
                scfg = merge_weights(load_yaml("scoring.yaml"), fresh.scoring_overrides)
                key = fp("classify")
                data = run_classify(
                    cache.load("timeline"), transcript, raw, bool(cache.load("chat").get("has_chat")), scfg,
                    load_yaml("candidates.yaml"), self._emotes(fresh), client, self.examples(fresh), previous, cancel,
                    lambda i, n: up["classify"](i / n if n else 1.0),
                    lambda partial: cache.save("classify", "partial", partial),
                )
                cache.save("classify", key, data)
                perf.devices["classify"] = f"llm:{client.model}" if client is not None else "rules"
                if data.get("failures"):
                    log.warning("analysis %s: %d of %d candidates fell back to the rules",
                                project_id, data["failures"], len(data.get("candidates", [])))

            await timed("classify", classify)
            if not cache.load("classify").get("failures"):  # failed ones are retried next time, do not share
                shared.publish("classify", classify_key, cache.path("classify"))

        if "scoring" in pending:
            old = read_scoring(cache)

            def scoring(cancel: threading.Event) -> None:
                run_scoring(self.store.load(project_id), cache)  # fresh: picks up saved weight overrides

            await timed("scoring", scoring)
            self.moments.after_pipeline_scoring(project_id, old)
        try:  # the streamer's typical loudness / chat speed (each VOD counted once)
            self.on_analyzed(self.store.load(project_id), cache.load("timeline")["columns"])
        except Exception:
            log.warning("analysis %s: streamer profile not updated", project_id, exc_info=True)
        return language


async def _all(*coros: Any) -> None:
    """Runs the branches together; the first failure (or a cancel) stops the others and is re-raised."""
    tasks = [asyncio.ensure_future(c) for c in coros]
    try:
        await asyncio.gather(*tasks)
    except BaseException:
        for t in tasks:
            t.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        raise


def _finish(a: ProjectAnalysis, status: AnalysisState, perf: _Perf, error: ProjectError | None = None) -> None:
    a.status = status
    a.task_id = None
    a.finished_at = time.time()
    a.error = error
    result = perf.result()
    if perf.timings:
        a.timings = perf.timings
    if result is not None:
        a.perf = result
        log.info("analysis perf: %s", result.model_dump_json())
