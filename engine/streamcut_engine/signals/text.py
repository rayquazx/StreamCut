"""Transcript signals per second: speech density, pauses, keywords/profanity, sentiment."""

from __future__ import annotations

import threading
from collections.abc import Callable
from typing import Any

import numpy as np

from ..media.ffmpeg import Cancelled
from ..analysis.config import Lexicon, tokenize
from .sentiment import SentimentModel


def _window_mean(x: np.ndarray, window: int) -> np.ndarray:
    if window <= 1 or len(x) == 0:
        return x
    kernel = np.ones(window) / window
    return np.convolve(x, kernel, mode="same")


def analyze_text(
    transcript: dict[str, Any],
    n_seconds: int,
    lexicons: dict[str, Lexicon],
    cfg: dict[str, Any],
    sentiment: SentimentModel | None,
    cancel: threading.Event,
    on_progress: Callable[[float], None] | None = None,
) -> dict[str, list[float]]:
    n = max(1, n_seconds)
    words_per_s = np.zeros(n, dtype=np.float32)
    speech = np.zeros(n, dtype=np.float32)
    pause = np.zeros(n, dtype=np.float32)
    exclaim = np.zeros(n, dtype=np.float32)
    kw = {kind: np.zeros(n, dtype=np.float32) for kind in lexicons}
    neg = np.zeros(n, dtype=np.float32)
    pos = np.zeros(n, dtype=np.float32)
    pause_min = float(cfg.get("pause_min_s", 0.4))

    segments = transcript.get("segments", [])
    words = [w for seg in segments for w in seg.get("words", [])]
    prev_end: float | None = None
    for w in words:
        s, e = float(w["s"]), max(float(w["e"]), float(w["s"]))
        i = min(int(s), n - 1)
        words_per_s[i] += 1
        a, b = int(s), int(np.ceil(e))
        for sec in range(max(a, 0), min(b, n)):
            speech[sec] += max(0.0, min(e, sec + 1) - max(s, sec))
        if prev_end is not None and s - prev_end >= pause_min:
            j = min(int(prev_end), n - 1)
            pause[j] = max(pause[j], s - prev_end)
        prev_end = e
        tokens = tokenize(w["w"])
        for kind, lex in lexicons.items():
            kw[kind][i] += sum(1 for t in tokens if lex.matches(t))
    if cancel.is_set():
        raise Cancelled()

    # Phrases across word boundaries ("какого черта") and exclamations, per segment.
    for seg in segments:
        tokens = tokenize(seg.get("text", ""))
        i = min(int(seg["s"]), n - 1)
        for kind, lex in lexicons.items():
            kw[kind][i] += sum(1 for p in lex.phrases if any(tokens[k : k + len(p)] == p for k in range(len(tokens))))
        exclaim[i] += seg.get("text", "").count("!")

    if sentiment is not None and segments:
        texts = [seg.get("text", "") for seg in segments]
        preds: list[dict[str, float]] = []
        for k in range(0, len(texts), 64):
            if cancel.is_set():
                raise Cancelled()
            preds += sentiment.predict(texts[k : k + 64])
            if on_progress:
                on_progress(min((k + 64) / len(texts), 1.0))
        for seg, pred in zip(segments, preds):
            a, b = max(int(seg["s"]), 0), min(int(np.ceil(seg["e"])) or 1, n)
            neg[a:b] = np.maximum(neg[a:b], pred.get("negative", 0.0))
            pos[a:b] = np.maximum(pos[a:b], pred.get("positive", 0.0))

    rate = _window_mean(words_per_s, int(cfg.get("speech_rate_window_s", 5)))
    return {
        "words": words_per_s.tolist(),
        "speech": np.clip(speech, 0, 1).tolist(),
        "speech_rate": rate.astype(np.float32).tolist(),
        "pause": pause.tolist(),
        "exclaim": exclaim.tolist(),
        **{f"kw_{kind}": arr.tolist() for kind, arr in kw.items()},
        "sent_neg": neg.tolist(),
        "sent_pos": pos.tolist(),
    }
