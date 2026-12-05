"""Audio signals per second: loudness (RMS dBFS, LUFS), relative peaks, sound events."""

from __future__ import annotations

import threading
from collections.abc import Callable
from pathlib import Path
from typing import Any, Protocol

import numpy as np

from ..resources import governor

from ..media.ffmpeg import Cancelled
from ..analysis import wav

SILENCE_DB = -70.0


class EventDetector(Protocol):
    def scores_per_second(self, samples: np.ndarray) -> np.ndarray: ...
    def class_indices(self, names: list[str]) -> list[int]: ...


def _biquad_response(b: tuple[float, float, float], a: tuple[float, float, float], w: np.ndarray) -> np.ndarray:
    z = np.exp(-1j * w)
    return np.abs((b[0] + b[1] * z + b[2] * z**2) / (a[0] + a[1] * z + a[2] * z**2))


def k_weighting_gain(n_fft: int, fs: int = wav.SAMPLE_RATE) -> np.ndarray:
    """|H(f)| of the ITU-R BS.1770 K-weighting (high shelf + high-pass) for an rfft grid."""
    w = 2 * np.pi * np.fft.rfftfreq(n_fft, 1 / fs) / fs
    # High shelf: +4 dB above ~1.7 kHz (RBJ design, as in pyloudnorm).
    g, fc, q = 3.99984385397, 1681.9744509555319, 0.7071752369554193
    big_a = 10 ** (g / 40)
    w0 = 2 * np.pi * fc / fs
    alpha = np.sin(w0) / (2 * q)
    cos = np.cos(w0)
    shelf_b = (
        big_a * ((big_a + 1) + (big_a - 1) * cos + 2 * np.sqrt(big_a) * alpha),
        -2 * big_a * ((big_a - 1) + (big_a + 1) * cos),
        big_a * ((big_a + 1) + (big_a - 1) * cos - 2 * np.sqrt(big_a) * alpha),
    )
    shelf_a = (
        (big_a + 1) - (big_a - 1) * cos + 2 * np.sqrt(big_a) * alpha,
        2 * ((big_a - 1) - (big_a + 1) * cos),
        (big_a + 1) - (big_a - 1) * cos - 2 * np.sqrt(big_a) * alpha,
    )
    # High-pass ~38 Hz.
    fc, q = 38.13547087613982, 0.5003270373253953
    w0 = 2 * np.pi * fc / fs
    alpha = np.sin(w0) / (2 * q)
    cos = np.cos(w0)
    hp_b = ((1 + cos) / 2, -(1 + cos), (1 + cos) / 2)
    hp_a = (1 + alpha, -2 * cos, 1 - alpha)
    return _biquad_response(shelf_b, shelf_a, w) * _biquad_response(hp_b, hp_a, w)


def rolling_median(x: np.ndarray, window: int) -> np.ndarray:
    if len(x) == 0:
        return x
    half = window // 2
    padded = np.pad(x, (half, window - half - 1), mode="edge")
    return np.median(np.lib.stride_tricks.sliding_window_view(padded, window), axis=1)


def _sigmoid(x: np.ndarray) -> np.ndarray:
    return 1.0 / (1.0 + np.exp(-np.clip(x, -50, 50)))


def analyze_audio(
    wav_path: Path,
    cfg: dict[str, Any],
    detector: EventDetector | None,
    cancel: threading.Event,
    on_progress: Callable[[float], None] | None = None,
) -> dict[str, list[float]]:
    total_s = max(1, int(np.ceil(wav.duration_s(wav_path))))
    block_s = int(cfg.get("block_s", 30))
    events: dict[str, list[str]] = cfg.get("events", {})
    groups = {name: detector.class_indices(classes) for name, classes in events.items()} if detector else {}

    rms_db = np.full(total_s, SILENCE_DB, dtype=np.float32)
    lufs = np.full(total_s, SILENCE_DB, dtype=np.float32)
    ev = {name: np.zeros(total_s, dtype=np.float32) for name in events}
    gain_cache: dict[int, np.ndarray] = {}

    for start, samples in wav.iter_blocks(wav_path, block_s):
        governor.wait_if_paused(cancel)
        if cancel.is_set():
            raise Cancelled()
        n = int(np.ceil(len(samples) / wav.SAMPLE_RATE))
        padded = np.pad(samples, (0, n * wav.SAMPLE_RATE - len(samples)))
        per_sec = padded.reshape(n, wav.SAMPLE_RATE)
        ms = np.mean(per_sec**2, axis=1)
        rms_db[start : start + n] = np.maximum(10 * np.log10(ms + 1e-12), SILENCE_DB)

        size = len(padded)
        if size not in gain_cache:
            gain_cache[size] = k_weighting_gain(size)
        weighted = np.fft.irfft(np.fft.rfft(padded) * gain_cache[size], n=size).reshape(n, wav.SAMPLE_RATE)
        kms = np.mean(weighted**2, axis=1)
        lufs[start : start + n] = np.maximum(-0.691 + 10 * np.log10(kms + 1e-12), SILENCE_DB)

        if detector is not None:
            scores = detector.scores_per_second(samples)[:n]
            for name, idx in groups.items():
                ev[name][start : start + len(scores)] = _sigmoid(scores[:, idx].max(axis=1))
        if on_progress:
            on_progress(min((start + n) / total_s, 1.0))

    baseline = rolling_median(rms_db, int(cfg.get("baseline_window_s", 60)))
    loud_rel = np.where(rms_db > SILENCE_DB + 1, rms_db - baseline, 0.0)
    return {
        "rms_db": rms_db.tolist(),
        "lufs": lufs.tolist(),
        "loud_rel": loud_rel.astype(np.float32).tolist(),
        **{name: arr.tolist() for name, arr in ev.items()},
    }
