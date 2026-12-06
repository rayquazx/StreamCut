"""Batched Whisper on the GPU: batch size by video memory, windows without VAD, out-of-memory retry."""

import threading
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

from streamcut_engine.models import CATALOG
from streamcut_engine.transcribe import WhisperTranscriber, auto_batch_size, fixed_windows

GB = 2**30


@pytest.mark.parametrize(
    ("name", "vram", "expected"),
    [
        ("whisper-small", 12 * GB, 16), ("whisper-turbo", 12 * GB, 8), ("whisper-medium", 12 * GB, 8),
        ("whisper-small", 8 * GB, 8), ("whisper-turbo", 8 * GB, 4),
        ("whisper-small", 6 * GB, 4), ("whisper-medium", 4 * GB, 2),
        ("whisper-small", None, 8),
    ],
)
def test_auto_batch_size_by_video_memory(name, vram, expected):
    assert auto_batch_size(Path("models") / name, vram) == expected


def test_fixed_windows_cover_the_audio_in_30s_pieces():
    w = fixed_windows(75.0)
    assert w == [{"start": 0.0, "end": 30.0}, {"start": 30.0, "end": 60.0}, {"start": 60.0, "end": 75.0}]
    assert fixed_windows(0.0) == []


def _seg(start, end, text="привет мир"):
    words = [SimpleNamespace(start=start, end=start + 0.4, word=" привет", probability=0.9),
             SimpleNamespace(start=start + 0.5, end=end, word=" мир", probability=0.8)]
    return SimpleNamespace(start=start, end=end, text=text, words=words, no_speech_prob=0.1, avg_logprob=-0.2)


class FakeBatched:
    """Runs out of memory above max_batch; records the calls."""

    def __init__(self, max_batch: int) -> None:
        self.max_batch = max_batch
        self.calls: list[dict] = []

    def transcribe(self, audio, batch_size, clip_timestamps, **kw):
        self.calls.append({"batch_size": batch_size, "clips": clip_timestamps, **kw})

        def gen():
            if batch_size > self.max_batch:
                raise RuntimeError("CUDA failed with error out of memory")
            yield _seg(1.0, 2.0)
            yield _seg(5.0, 6.0)

        return gen(), None


def _gpu_transcriber(batched: FakeBatched, batch_size: int) -> WhisperTranscriber:
    tr = WhisperTranscriber.__new__(WhisperTranscriber)  # no model load: only the batched path is exercised
    tr.cfg, tr.device, tr.batched, tr.batch_size, tr.model = {}, "cuda", batched, batch_size, None
    return tr


def test_batched_run_halves_the_batch_on_out_of_memory():
    fake = FakeBatched(max_batch=4)
    tr = _gpu_transcriber(fake, 16)
    seen: list[float] = []
    out = tr._run(np.zeros(16000 * 10, dtype=np.float32), "ru", threading.Event(), seen.append, vad=True)
    assert [c["batch_size"] for c in fake.calls] == [16, 8, 4]
    assert tr.batch_size == 4
    assert [s["s"] for s in out] == [1.0, 5.0] and out[0]["words"][0]["w"] == "привет"
    assert fake.calls[-1]["word_timestamps"] is True and fake.calls[-1]["clips"] is None


def test_batched_without_vad_passes_fixed_windows():
    fake = FakeBatched(max_batch=16)
    tr = _gpu_transcriber(fake, 8)
    tr._run(np.zeros(16000 * 45, dtype=np.float32), "ru", threading.Event(), lambda t: None, vad=False)
    call = fake.calls[0]
    assert call["vad_filter"] is False and call["clips"] == fixed_windows(45.0)


def test_out_of_memory_at_batch_one_is_raised():
    tr = _gpu_transcriber(FakeBatched(max_batch=0), 1)
    with pytest.raises(RuntimeError, match="out of memory"):
        tr._run(np.zeros(16000, dtype=np.float32), "ru", threading.Event(), lambda t: None, vad=True)


def test_other_errors_are_not_retried():
    class Broken(FakeBatched):
        def transcribe(self, audio, batch_size, clip_timestamps, **kw):
            self.calls.append({})
            raise ValueError("bad audio")

    fake = Broken(16)
    tr = _gpu_transcriber(fake, 16)
    with pytest.raises(ValueError):
        tr._run(np.zeros(16000, dtype=np.float32), "ru", threading.Event(), lambda t: None, vad=True)
    assert len(fake.calls) == 1


def test_turbo_is_in_the_catalog_with_its_mel_config():
    spec = CATALOG["whisper-turbo"]
    names = {dst for _, dst, _ in spec.files}
    assert {"model.bin", "config.json", "preprocessor_config.json", "tokenizer.json", "vocabulary.json"} == names
    assert all(len(sha) == 64 for _, _, sha in spec.files)
    assert "0a363e9161cbc7ed1431c9597a8ceaf0c4f78fcf" in spec.files[0][0]
