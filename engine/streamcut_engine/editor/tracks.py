"""Timeline tracks for the editor: audio waveform, chat activity and word boundaries in a source range."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import numpy as np

from ..analysis import wav

WAVE_PER_S = 50  # waveform buckets per second
MAX_SPAN_S = 900.0  # one request never reads more than 15 minutes of audio


def waveform(path: Path, start: float, end: float, per_s: int = WAVE_PER_S) -> list[float]:
    """Peak |amplitude| per bucket, 0..1 (the loudest ~0.5 % of the range reach 1)."""
    samples = wav.read_range(path, start, end)
    n = max(1, int(round((end - start) * per_s)))
    if samples.size == 0:
        return [0.0] * n
    edges = np.linspace(0, samples.size, n + 1).astype(np.int64)
    peaks = np.array([np.abs(samples[a:b]).max() if b > a else 0.0 for a, b in zip(edges[:-1], edges[1:])],
                     dtype=np.float32)
    top = float(np.percentile(peaks, 99.5))  # one click or shout does not flatten the rest
    if top > 0:
        peaks = np.sqrt(np.minimum(peaks / top, 1.0))  # perceptual: quiet speech stays visible
    return [round(float(v), 3) for v in peaks]


def chat_activity(timeline: dict[str, Any] | None, has_chat: bool, start: float, end: float) -> list[float] | None:
    """Chat speed per second relative to the VOD's usual speed (1 = usual), or None without chat."""
    if not has_chat or not timeline:
        return None
    ratio = (timeline.get("columns") or {}).get("chat_ratio")
    if not ratio:
        return None
    a, b = max(0, int(start)), max(0, int(np.ceil(end)))
    out = [round(float(v), 2) for v in ratio[a:b]]
    return out + [0.0] * max(0, (b - a) - len(out))


def word_bounds(segments: list[dict[str, Any]] | None, start: float, end: float) -> list[tuple[float, float]]:
    """(start, end) of every transcribed word that overlaps the range, in time order."""
    out: list[tuple[float, float]] = []
    for seg in segments or []:
        if seg.get("e", 0) < start or seg.get("s", 0) > end:
            continue
        for w in seg.get("words") or []:
            s, e = float(w.get("s", 0)), float(w.get("e", 0))
            if e >= start and s <= end:
                out.append((round(s, 3), round(e, 3)))
    out.sort()
    return out
