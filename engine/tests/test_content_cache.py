"""Content signatures and the shared analysis results store."""

import os
import time

from streamcut_engine import cache as regen
from streamcut_engine.analysis import cache as acache
from streamcut_engine.analysis.cache import SharedResults, content_sig


def test_content_sig_ignores_mtime_and_sees_content(tmp_path):
    a, b = tmp_path / "a.json", tmp_path / "b.json"
    a.write_bytes(b'{"x":1}')
    b.write_bytes(b'{"x":1}')
    sig = content_sig(a)
    assert sig == content_sig(b)
    os.utime(a, (time.time() + 50, time.time() + 50))
    assert content_sig(a) == sig
    a.write_bytes(b'{"x":2}')
    assert content_sig(a) != sig
    assert content_sig(tmp_path / "missing") is None


def test_big_files_are_sampled_not_read_whole(tmp_path, monkeypatch):
    monkeypatch.setattr(acache, "FULL_HASH_MAX", 1024)
    monkeypatch.setattr(acache, "SAMPLE_BYTES", 256)
    data = bytearray(os.urandom(10_000))
    f = tmp_path / "audio.wav"
    f.write_bytes(bytes(data))
    sig = content_sig(f)
    data[5000] ^= 0xFF  # in the middle sample (4872..5128)
    f.write_bytes(bytes(data))
    assert content_sig(f) != sig
    data[5000] ^= 0xFF
    data[2000] ^= 0xFF  # outside every sample: same size, same samples -> same signature (by design)
    f.write_bytes(bytes(data))
    assert content_sig(f) == sig


def test_shared_results_round_trip_and_clear(tmp_path):
    root = tmp_path / "shared"
    store = SharedResults("media1", root)
    src = tmp_path / "p1" / "transcribe.json"
    src.parent.mkdir()
    src.write_text('{"_meta":{"fingerprint":"f"},"segments":[]}', encoding="utf-8")
    dst = tmp_path / "p2" / "analysis" / "transcribe.json"
    assert not store.fetch("transcribe", "k", dst)
    store.publish("transcribe", "k", src)
    assert store.fetch("transcribe", "k", dst) and dst.read_bytes() == src.read_bytes()
    assert not store.fetch("transcribe", "other-key", dst.with_name("x.json"))
    assert not SharedResults(None, root).fetch("transcribe", "k", dst)  # no audio, no sharing


def test_clear_cache_also_drops_shared_results(tmp_path, monkeypatch):
    root = tmp_path / "user" / "analysis-cache"
    monkeypatch.setenv("STREAMCUT_ANALYSIS_CACHE_DIR", str(root))
    (root / "media1").mkdir(parents=True)
    (root / "media1" / "audio-k.json").write_bytes(b"x" * 100)
    projects = tmp_path / "projects"
    projects.mkdir()
    assert regen.size(projects) == (100, 1)
    assert regen.clear(projects) == 100
    assert regen.size(projects) == (0, 0)
