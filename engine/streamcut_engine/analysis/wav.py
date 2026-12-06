"""Reading the 16 kHz mono PCM WAV produced in stage 2, block by block."""

from __future__ import annotations

import wave
from collections.abc import Iterator
from pathlib import Path

import numpy as np

from ..errors import EngineError

SAMPLE_RATE = 16_000


def _open(path: Path) -> wave.Wave_read:
    try:
        wf = wave.open(str(path), "rb")
    except (OSError, wave.Error, EOFError) as exc:
        raise EngineError("audio_unreadable", f"Cannot read {path}: {exc}", 422) from exc
    if wf.getframerate() != SAMPLE_RATE or wf.getnchannels() != 1 or wf.getsampwidth() != 2:
        wf.close()
        raise EngineError("audio_unreadable", f"{path} must be 16 kHz mono s16", 422)
    return wf


def duration_s(path: Path) -> float:
    with _open(path) as wf:
        return wf.getnframes() / SAMPLE_RATE


def _to_float(raw: bytes) -> np.ndarray:
    out = np.frombuffer(raw, dtype="<i2").astype(np.float32)
    out *= 1.0 / 32768.0  # in place: a 10-minute chunk is 38 MB as float32, no second copy
    return out


def iter_blocks(path: Path, block_s: float = 30.0) -> Iterator[tuple[int, np.ndarray]]:
    """Yield (start_second, samples) in whole-second aligned blocks."""
    block = int(block_s) * SAMPLE_RATE
    with _open(path) as wf:
        start = 0
        while True:
            raw = wf.readframes(block)
            if not raw:
                return
            yield start // SAMPLE_RATE, _to_float(raw)
            start += block


def read_range(path: Path, start_s: float, end_s: float) -> np.ndarray:
    with _open(path) as wf:
        total = wf.getnframes()
        a = max(0, min(total, int(start_s * SAMPLE_RATE)))
        b = max(a, min(total, int(end_s * SAMPLE_RATE)))
        wf.setpos(a)
        return _to_float(wf.readframes(b - a))
