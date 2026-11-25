import threading
import wave

import pytest

from streamcut_engine.errors import EngineError
from streamcut_engine.media import ffmpeg


def test_probe_synthetic_video(sample_video):
    info = ffmpeg.probe(sample_video)
    assert info.width == 320
    assert info.height == 240
    assert info.fps == 30
    assert info.video_codec == "h264"
    assert info.audio_codec == "aac"
    assert info.has_audio
    assert info.duration_s == pytest.approx(3.0, abs=0.1)
    assert info.size_bytes == sample_video.stat().st_size
    assert "mp4" in (info.container or "")


def test_probe_video_without_audio(silent_video):
    info = ffmpeg.probe(silent_video)
    assert not info.has_audio
    assert info.audio_codec is None


def test_probe_missing_file(tmp_path):
    with pytest.raises(EngineError) as e:
        ffmpeg.probe(tmp_path / "nope.mp4")
    assert e.value.code == "file_not_found"


def test_probe_garbage_file(tmp_path):
    bad = tmp_path / "bad.mp4"
    bad.write_bytes(b"definitely not a video" * 100)
    with pytest.raises(EngineError) as e:
        ffmpeg.probe(bad)
    assert e.value.code == "file_unreadable"


def test_extract_audio_16k_mono(sample_video, tmp_path):
    seen: list[float] = []
    dst = ffmpeg.extract_audio(sample_video, tmp_path / "audio.wav", 3.0, threading.Event(), seen.append)
    with wave.open(str(dst)) as w:
        assert w.getframerate() == 16000
        assert w.getnchannels() == 1
        assert w.getsampwidth() == 2
        assert w.getnframes() / 16000 == pytest.approx(3.0, abs=0.1)
    assert not (tmp_path / "audio.tmp.wav").exists()
    assert seen and seen == sorted(seen)


def test_extract_audio_cancel_leaves_no_file(sample_video, tmp_path):
    cancel = threading.Event()
    cancel.set()
    with pytest.raises(ffmpeg.Cancelled):
        ffmpeg.extract_audio(sample_video, tmp_path / "audio.wav", 3.0, cancel)
    assert not (tmp_path / "audio.wav").exists()
    assert not (tmp_path / "audio.tmp.wav").exists()


def test_make_poster(sample_video, tmp_path):
    poster = ffmpeg.make_poster(sample_video, tmp_path / "cache" / "poster.jpg", 3.0, threading.Event())
    assert poster.read_bytes()[:2] == b"\xff\xd8"  # JPEG magic
