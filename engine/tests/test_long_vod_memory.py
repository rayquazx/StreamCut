"""Long VODs: analysis memory must not grow with the audio.

The full pipeline (fake transcriber and YAMNet, real audio/text/chat/timeline/classify/scoring code) runs on
two synthetic lengths and the extra peak memory per extra second of media is compared with what holding the
audio would cost: 32 KB/s as 16-bit PCM, 64 KB/s as float32. Per-second features (a few dozen columns,
36 000 rows for 10 h) are allowed to grow linearly and stay far below that.

The default run compares 10 and 40 minutes; 1 h vs 6 h is opt-in: npm run test:engine -- -m slow
"""

from __future__ import annotations

import gc
import json
import tracemalloc
import wave
from pathlib import Path

import numpy as np
import pytest

from streamcut_engine.projects import ProjectStore
from streamcut_engine.schemas import ProjectMetadata, ProjectSource, ProjectStatus, SourceKind

from .analysis_fakes import SR, FakeTranscriber
from .conftest import TOKEN
from .test_analysis_pipeline import Holder, client_for, wait_task

# Holding the whole 16-bit audio once costs 32 KB per media second. Measured: ~0.8 KB/s for 10 vs 40 min,
# ~3.1 KB/s for 1 h vs 6 h (per-second feature columns of the steps that run side by side; 10 h -> ~190 MB peak).
# A second 10-minute chunk kept alive by mistake shows as ~19 KB/s in the default run.
MAX_BYTES_PER_MEDIA_SECOND = 6_000


def write_long_wav(path: Path, seconds: int) -> None:
    """Quiet noise ("speech") with a loud burst every 5 minutes, written block by block."""
    rng = np.random.default_rng(1)
    noise = (0.1 * rng.standard_normal(30 * SR)).astype(np.float32)
    t = np.arange(2 * SR) / SR
    burst = (0.9 * np.sin(2 * np.pi * 440 * t)).astype(np.float32)
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(SR)
        for start in range(0, seconds, 30):
            block = noise[: (min(seconds, start + 30) - start) * SR].copy()
            if start % 300 == 0 and len(block) >= len(burst):
                block[: len(burst)] = burst
            w.writeframes((np.clip(block, -1, 1) * 32767).astype("<i2").tobytes())


def make_long_project(projects_dir: Path, seconds: int) -> str:
    store = ProjectStore(projects_dir)
    p = store.create(f"long-{seconds}", ProjectSource(kind=SourceKind.file), ProjectMetadata(title="long"))
    write_long_wav(Path(p.dir) / "audio.wav", seconds)
    p.paths.audio = "audio.wav"
    # ~1 message per 2 s, a KEKW burst after every loud spot
    comments = [{"t": float(s), "user": f"u{s % 50}", "text": "ok", "emotes": []} for s in range(0, seconds, 2)]
    comments += [{"t": s + 2 + i * 0.1, "user": f"v{i}", "text": "KEKW", "emotes": ["KEKW"]}
                 for s in range(0, seconds, 300) for i in range(20)]
    comments.sort(key=lambda c: c["t"])
    (Path(p.dir) / "chat.json").write_text(json.dumps({"comments": comments}), encoding="utf-8")
    p.paths.chat = "chat.json"
    p.status = ProjectStatus.ready
    store.save(p)
    return p.id


def analysis_peak(c, ws, pid: str) -> int:
    """Extra traced memory at the peak of one full analysis, in bytes."""
    gc.collect()
    tracemalloc.reset_peak()
    before, _ = tracemalloc.get_traced_memory()
    task = c.post(f"/projects/{pid}/analysis", json={}).json()
    updates = wait_task(ws, task["id"])
    assert updates[-1]["status"] == "done", updates[-1]
    _, peak = tracemalloc.get_traced_memory()
    return peak - before


@pytest.mark.parametrize(
    "short_s,long_s",
    [
        pytest.param(600, 2400, id="10min-vs-40min"),
        pytest.param(3600, 6 * 3600, id="1h-vs-6h", marks=pytest.mark.slow),
    ],
)
def test_analysis_memory_does_not_follow_audio_length(projects_dir, short_s, long_s):
    warm = make_long_project(projects_dir, 120)
    short = make_long_project(projects_dir, short_s)
    long_ = make_long_project(projects_dir, long_s)
    holder = Holder(FakeTranscriber())
    tracemalloc.start()
    try:
        with client_for(projects_dir, holder) as c, c.websocket_connect(f"/ws?token={TOKEN}") as ws:
            ws.receive_text()
            analysis_peak(c, ws, warm)  # imports, configs, lexicons: one-off allocations
            peak_short = analysis_peak(c, ws, short)
            peak_long = analysis_peak(c, ws, long_)
    finally:
        tracemalloc.stop()
    per_second = (peak_long - peak_short) / (long_s - short_s)
    print(f"peak {short_s}s: {peak_short / 2**20:.1f} MB, {long_s}s: {peak_long / 2**20:.1f} MB, "
          f"{per_second:.0f} B per media second")
    assert per_second < MAX_BYTES_PER_MEDIA_SECOND
