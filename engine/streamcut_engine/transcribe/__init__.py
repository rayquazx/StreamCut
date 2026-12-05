"""Chunked, resumable transcription with word timestamps.

Long audio is split into ~chunk_s pieces cut at the quietest moment near the
boundary (so words are not split). Every finished chunk is appended to
analysis/transcript.partial.jsonl; after a cancel/crash the next run resumes
from the last finished chunk. The final transcript.json is written by the
pipeline (StepStore) and the partial file is removed.
"""

from __future__ import annotations

import json
import logging
import re
import threading
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any, Protocol

import numpy as np

from ..resources import governor

from ..media.ffmpeg import Cancelled
from ..analysis import wav

log = logging.getLogger(__name__)

PARTIAL_FILE = "transcript.partial.jsonl"
Segment = dict[str, Any]  # {"s", "e", "text", "words": [{"s", "e", "w", "p"}]}


class Transcriber(Protocol):
    def detect_language(self, audio: np.ndarray, languages: list[str]) -> tuple[str, float]: ...

    def transcribe(
        self,
        audio: np.ndarray,
        language: str,
        cancel: threading.Event,
        on_progress: Callable[[float], None],
    ) -> list[Segment]:
        """Segments with times relative to the start of `audio`."""
        ...


class WhisperTranscriber:
    """faster-whisper (CTranslate2). CPU int8 by default; CUDA float16 when asked and available."""

    def __init__(self, model_dir: Path, cfg: dict[str, Any]) -> None:
        from faster_whisper import WhisperModel

        self.cfg = cfg
        from ..models import cuda

        device = cfg.get("device", "cpu")  # Settings -> ai_device (analysis.yaml is the fallback)
        threads = int(cfg.get("cpu_threads", 0)) or (governor.threads() if governor.limited() else 0)
        error = None
        if cuda.want_cuda(device):
            try:
                self.model = WhisperModel(str(model_dir), device="cuda", compute_type="float16")
                self.device = "cuda"
                cuda.last_used.update(device="cuda", error=None)
                log.info("whisper on CUDA")
                return
            except Exception as exc:  # noqa: BLE001 - missing CUDA libs / unsupported GPU
                error = str(exc)[:300]
                log.warning("CUDA unavailable for whisper (%s), falling back to CPU", exc)
        elif device == "cuda":
            error = "no NVIDIA GPU found"
        self.model = WhisperModel(
            str(model_dir), device="cpu", compute_type=cfg.get("compute_type", "int8"), cpu_threads=threads
        )
        self.device = "cpu"
        cuda.last_used.update(device="cpu", error=error)

    def detect_language(self, audio: np.ndarray, languages: list[str]) -> tuple[str, float]:
        _, _, probs = self.model.detect_language(audio=audio, vad_filter=True, language_detection_segments=4)
        allowed = [(lang, p) for lang, p in probs if lang in languages]
        if not allowed:
            return languages[0], 0.0
        return max(allowed, key=lambda x: x[1])

    def _run(self, audio, language, cancel, on_progress, vad: bool) -> list[Segment]:
        segments, _ = self.model.transcribe(
            audio,
            language=language,
            word_timestamps=True,
            vad_filter=vad,
            vad_parameters={"min_silence_duration_ms": int(self.cfg.get("vad_min_silence_ms", 500))} if vad else None,
            beam_size=int(self.cfg.get("beam_size", 1)),
            condition_on_previous_text=False,  # avoids repetition loops on long streams
        )
        max_no_speech = float(self.cfg.get("max_no_speech_prob", 0.6))
        drop = {normalize_phrase(x) for x in self.cfg.get("drop_phrases", [])}
        out: list[Segment] = []
        for seg in segments:  # generator: decoding happens while iterating
            governor.wait_if_paused(cancel)
            if cancel.is_set():
                raise Cancelled()
            on_progress(seg.end)
            text = seg.text.strip()
            if not vad and seg.no_speech_prob > max_no_speech and seg.avg_logprob < -1.0:
                continue
            if not text or normalize_phrase(text) in drop:
                continue
            words = [
                {"s": round(w.start, 2), "e": round(w.end, 2), "w": w.word.strip(), "p": round(w.probability, 3)}
                for w in (seg.words or [])
                if w.word.strip()
            ]
            out.append({"s": round(seg.start, 2), "e": round(seg.end, 2), "text": text, "words": words})
        return out

    def transcribe(self, audio, language, cancel, on_progress):
        out = self._run(audio, language, cancel, on_progress, vad=True)
        # Silero VAD drops speech over loud music/game audio. If it kept far less
        # speech than there is non-silent audio, redo the chunk without VAD.
        active = active_seconds(audio)
        speech = sum(seg["e"] - seg["s"] for seg in out)
        if active >= 10 and speech < float(self.cfg.get("vad_fallback_ratio", 0.15)) * active:
            log.info("VAD kept %.0fs of speech in %.0fs of active audio - retrying without VAD", speech, active)
            out = self._run(audio, language, cancel, on_progress, vad=False)
        return out


def normalize_phrase(text: str) -> str:
    return re.sub(r"[^\w ]+", "", text.lower()).strip()


def active_seconds(audio: np.ndarray, threshold_db: float = -45.0) -> float:
    n = len(audio) // wav.SAMPLE_RATE
    if n == 0:
        return 0.0
    rms = np.sqrt(np.mean(audio[: n * wav.SAMPLE_RATE].reshape(n, wav.SAMPLE_RATE) ** 2, axis=1))
    return float(np.sum(20 * np.log10(rms + 1e-9) > threshold_db))


def _quietest_cut(wav_path: Path, target: float, search: float) -> float:
    """Second with the lowest RMS in [target - search, target]."""
    start = max(0.0, target - search)
    samples = wav.read_range(wav_path, start, target)
    win = wav.SAMPLE_RATE // 2
    if len(samples) < win * 2:
        return target
    n = len(samples) // win
    rms = np.sqrt(np.mean(samples[: n * win].reshape(n, win) ** 2, axis=1))
    return start + (int(np.argmin(rms)) + 0.5) * 0.5


def _shift(segments: list[Segment], offset: float) -> list[Segment]:
    for seg in segments:
        seg["s"] = round(seg["s"] + offset, 2)
        seg["e"] = round(seg["e"] + offset, 2)
        for w in seg["words"]:
            w["s"] = round(w["s"] + offset, 2)
            w["e"] = round(w["e"] + offset, 2)
    return segments


def _chunk_language(
    transcriber: Transcriber, audio: np.ndarray, languages: list[str], chunks: list[dict[str, Any]],
    header: dict[str, Any], cfg: dict[str, Any],
) -> str:
    """Streams switch RU <-> EN: detect per chunk. An unsure guess (music, game audio) keeps the previous one."""
    previous = chunks[-1].get("language", header["language"]) if chunks else header["language"]
    if len(languages) < 2:
        return languages[0] if languages else previous
    language, prob = transcriber.detect_language(audio, languages)
    if prob < float(cfg.get("language_min_prob", 0.6)):
        return previous
    if language != previous:
        log.info("language switch at chunk %d: %s -> %s (%.2f)", len(chunks), previous, language, prob)
    return language


def majority_language(spans: list[dict[str, Any]], fallback: str) -> str:
    """The language spoken for the most time (the stream's main language)."""
    totals: dict[str, float] = {}
    for sp in spans:
        totals[sp["language"]] = totals.get(sp["language"], 0.0) + sp["end"] - sp["start"]
    return max(totals, key=lambda k: totals[k]) if totals else fallback


def run_transcription(
    wav_path: Path,
    analysis_dir: Path,
    transcriber: Transcriber,
    cfg: dict[str, Any],
    fingerprint: str,
    cancel: threading.Event,
    on_progress: Callable[[float, float | None], None],
) -> dict[str, Any]:
    """Returns {"language", "language_probability", "languages", "duration_s", "segments"}; resumes from the partial file.

    The language is detected per chunk (when several are allowed); "language" is the majority by time and
    "languages" lists the per-chunk spans.
    """
    total = wav.duration_s(wav_path)
    chunk_s = float(cfg.get("chunk_s", 600))
    search_s = float(cfg.get("chunk_search_s", 20))
    languages = list(cfg.get("languages", ["ru", "en"]))
    partial = analysis_dir / PARTIAL_FILE
    analysis_dir.mkdir(parents=True, exist_ok=True)

    header: dict[str, Any] | None = None
    chunks: list[dict[str, Any]] = []
    if partial.is_file():
        lines = [json.loads(x) for x in partial.read_text(encoding="utf-8").splitlines() if x.strip()]
        if lines and lines[0].get("fingerprint") == fingerprint:
            header, chunks = lines[0], lines[1:]
            log.info("resuming transcription after %.0fs", chunks[-1]["end"] if chunks else 0)
        else:
            partial.unlink()

    if header is None:
        probe = wav.read_range(wav_path, 0, min(total, chunk_s))
        language, prob = transcriber.detect_language(probe, languages)
        header = {"fingerprint": fingerprint, "language": language, "language_probability": round(prob, 3)}
        partial.write_text(json.dumps(header) + "\n", encoding="utf-8")
        log.info("language: %s (%.2f)", language, prob)

    pos = chunks[-1]["end"] if chunks else 0.0
    resumed_from = pos
    started = time.monotonic()

    furthest = [pos]

    def report(done_s: float) -> None:
        done_s = furthest[0] = max(min(done_s, total), furthest[0])  # monotonic (VAD retries restart a chunk)
        work = done_s - resumed_from
        elapsed = time.monotonic() - started
        eta = elapsed / work * (total - done_s) if work > 5 and elapsed > 1 else None
        on_progress(done_s / total if total else 1.0, eta)

    report(pos)
    while pos < total - 0.5:
        governor.wait_if_paused(cancel)
        if cancel.is_set():
            raise Cancelled()
        end = total if pos + chunk_s >= total - search_s else _quietest_cut(wav_path, pos + chunk_s, search_s)
        audio = wav.read_range(wav_path, pos, end)
        base = pos
        language = _chunk_language(transcriber, audio, languages, chunks, header, cfg) if pos > 0 else header["language"]
        segments = transcriber.transcribe(audio, language, cancel, lambda t: report(base + t))
        chunk = {"start": round(pos, 2), "end": round(end, 2), "language": language, "segments": _shift(segments, pos)}
        with partial.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(chunk, ensure_ascii=False) + "\n")
        chunks.append(chunk)
        pos = end
        report(pos)

    spans = [{"start": c["start"], "end": c["end"], "language": c.get("language", header["language"])} for c in chunks]
    return {
        "language": majority_language(spans, header["language"]),
        "language_probability": header["language_probability"],
        "languages": spans,
        "duration_s": round(total, 2),
        "segments": [seg for c in chunks for seg in c["segments"]],
    }
