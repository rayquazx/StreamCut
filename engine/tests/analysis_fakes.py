"""Synthetic audio + fake ML engines for analysis tests (no model downloads)."""

from __future__ import annotations

import threading
import time
import wave
from pathlib import Path

import numpy as np

from streamcut_engine.analysis.pipeline import AnalysisEngines
from streamcut_engine.media.ffmpeg import Cancelled

SR = 16_000


def write_wav(path: Path, samples: np.ndarray) -> Path:
    pcm = (np.clip(samples, -1, 1) * 32767).astype("<i2")
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(SR)
        w.writeframes(pcm.tobytes())
    return path


def tone(seconds: float, freq: float = 440.0, amp: float = 0.5) -> np.ndarray:
    t = np.arange(int(seconds * SR)) / SR
    return (amp * np.sin(2 * np.pi * freq * t)).astype(np.float32)


def silence(seconds: float) -> np.ndarray:
    return np.zeros(int(seconds * SR), dtype=np.float32)


def speechy(seconds: float, amp: float = 0.1) -> np.ndarray:
    """Quiet noise standing in for speech."""
    rng = np.random.default_rng(0)
    return (amp * rng.standard_normal(int(seconds * SR))).astype(np.float32)


class FakeTranscriber:
    """One segment of two words every 4 s of non-silent audio. Can block to test cancel/resume."""

    def __init__(self, gate: threading.Event | None = None, block_after_calls: int | None = None) -> None:
        self.calls: list[tuple[int, str]] = []
        self.gate = gate
        self.block_after_calls = block_after_calls

    def detect_language(self, audio, languages):
        return "ru", 0.99

    def transcribe(self, audio, language, cancel, on_progress):
        self.calls.append((len(audio), language))
        if self.block_after_calls is not None and len(self.calls) > self.block_after_calls:
            while not cancel.is_set():
                on_progress(0.0)  # keep progress flowing like a real decoder
                if self.gate is not None and self.gate.wait(0.02):
                    break
                time.sleep(0.02)
            if cancel.is_set():
                raise Cancelled()
        dur = len(audio) / SR
        out = []
        t = 0.0
        while t + 2 <= dur:
            if np.abs(audio[int(t * SR) : int((t + 2) * SR)]).max() > 0.01:
                out.append({
                    "s": t, "e": t + 1.6, "text": "блин это смешно!",
                    "words": [
                        {"s": t, "e": t + 0.5, "w": "блин", "p": 0.9},
                        {"s": t + 0.6, "e": t + 1.0, "w": "это", "p": 0.9},
                        {"s": t + 1.1, "e": t + 1.6, "w": "смешно!", "p": 0.9},
                    ],
                })
            t += 4
            on_progress(t)
        return out


class FakeEvents:
    """Laughter score follows loudness: loud seconds 'laugh'."""

    labels = ["Laughter", "Giggle", "Belly laugh", "Chuckle, chortle", "Snicker", "Screaming", "Shout", "Yell",
              "Applause", "Cheering", "Clapping", "Crying, sobbing", "Whimper", "Wail, moan", "Crowd", "Sigh",
              "Gasp", "Groan"]

    def class_indices(self, names):
        return [self.labels.index(n) for n in names]

    def scores_per_second(self, samples):
        n = int(np.ceil(len(samples) / SR))
        out = np.full((n, len(self.labels)), -10.0, dtype=np.float32)
        for s in range(n):
            if np.sqrt(np.mean(samples[s * SR : (s + 1) * SR] ** 2)) > 0.3:  # loud seconds only
                out[s, 0] = 5.0
        return out


class FakeSentiment:
    def predict(self, texts):
        return [{"positive": 0.7, "neutral": 0.2, "negative": 0.1} for _ in texts]


def fake_engines(transcriber: FakeTranscriber | None = None) -> AnalysisEngines:
    tr = transcriber or FakeTranscriber()
    return AnalysisEngines(
        transcriber=lambda model, cfg: tr,
        events=FakeEvents,
        sentiment=FakeSentiment,
        required_models=lambda pending, model, cfg: [],
    )
