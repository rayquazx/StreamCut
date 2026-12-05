"""Model download without the internet: resume, sha256 checks, folders (local HTTP server)."""

from __future__ import annotations

import hashlib
import http.server
import threading
from pathlib import Path

import pytest

from streamcut_engine import models
from streamcut_engine.errors import EngineError
from streamcut_engine.models import DONE_MARKER, ModelSpec, TransferMeter

PAYLOAD = bytes(range(256)) * 4096  # 1 MiB


class RangeHandler(http.server.BaseHTTPRequestHandler):
    """Serves PAYLOAD at any path and honours `Range: bytes=N-`; records the ranges asked for."""

    ranges: list[str | None] = []
    body = PAYLOAD

    def do_GET(self) -> None:  # noqa: N802
        rng = self.headers.get("Range")
        type(self).ranges.append(rng)
        start = int(rng.split("=")[1].rstrip("-")) if rng else 0
        data = self.body[start:]
        self.send_response(206 if rng else 200)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *args: object) -> None:
        pass


@pytest.fixture()
def server():
    RangeHandler.ranges = []
    RangeHandler.body = PAYLOAD
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), RangeHandler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{srv.server_address[1]}"
    srv.shutdown()


@pytest.fixture()
def catalog(monkeypatch, tmp_path, server):
    sha = hashlib.sha256(PAYLOAD).hexdigest()
    spec = ModelSpec("toy", "test", len(PAYLOAD), ((f"{server}/model.bin", "model.bin", sha),))
    monkeypatch.setitem(models.CATALOG, "toy", spec)
    monkeypatch.setenv("STREAMCUT_MODELS_DIR", str(tmp_path / "models"))
    monkeypatch.delenv("STREAMCUT_BUNDLED_MODELS_DIR", raising=False)
    return tmp_path / "models" / "toy"


def test_download_checks_hash_and_marks_complete(catalog):
    seen: list[tuple[int, int | None]] = []
    folder = models.ensure_model("toy", threading.Event(), lambda d, t: seen.append((d, t)))
    assert folder == catalog
    assert (folder / "model.bin").read_bytes() == PAYLOAD
    assert (folder / DONE_MARKER).is_file()
    assert seen[-1][0] == len(PAYLOAD)
    assert models.is_installed("toy")


def test_resumes_from_the_partial_file(catalog):
    catalog.mkdir(parents=True)
    (catalog / "model.bin.part").write_bytes(PAYLOAD[:300_000])  # the connection dropped here
    models.ensure_model("toy", threading.Event())
    assert RangeHandler.ranges == ["bytes=300000-"]
    assert (catalog / "model.bin").read_bytes() == PAYLOAD


def test_corrupt_file_is_deleted_and_the_retry_downloads_again(catalog):
    RangeHandler.body = b"x" * len(PAYLOAD)  # wrong bytes (proxy page, broken mirror)
    with pytest.raises(EngineError) as err:
        models.ensure_model("toy", threading.Event())
    assert err.value.code == "model_corrupt"
    assert not (catalog / "model.bin").exists()
    assert not (catalog / DONE_MARKER).exists()
    RangeHandler.body = PAYLOAD
    models.ensure_model("toy", threading.Event())  # "Повторить"
    assert models.is_installed("toy")


def test_no_network_is_a_clear_error(monkeypatch, tmp_path):
    spec = ModelSpec("toy", "test", 10, (("http://127.0.0.1:9/none", "model.bin", "0" * 64),))  # port 9: nothing listens
    monkeypatch.setitem(models.CATALOG, "toy", spec)
    monkeypatch.setenv("STREAMCUT_MODELS_DIR", str(tmp_path))
    with pytest.raises(EngineError) as err:
        models.ensure_model("toy", threading.Event())
    assert err.value.code == "model_download_failed"
    assert err.value.params == {"model": "toy"}


def test_not_enough_disk_space_is_reported_before_downloading(catalog, monkeypatch):
    from collections import namedtuple

    usage = namedtuple("usage", "total used free")
    monkeypatch.setattr(models.shutil, "disk_usage", lambda _p: usage(10**12, 10**12, 1000))
    with pytest.raises(EngineError) as err:
        models.ensure_model("toy", threading.Event())
    assert err.value.code == "disk_full"
    assert err.value.params["free_bytes"] == 1000 and err.value.params["need_bytes"] > len(PAYLOAD)
    assert RangeHandler.ranges == []  # nothing was downloaded


def test_windows_folders_downloads_local_and_beta1_copy_is_reused(monkeypatch, tmp_path):
    monkeypatch.setattr(models.sys, "platform", "win32")
    for var in ("STREAMCUT_MODELS_DIR", "STREAMCUT_DATA_DIR", "STREAMCUT_BUNDLED_MODELS_DIR"):
        monkeypatch.delenv(var, raising=False)
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "Local"))
    monkeypatch.setenv("APPDATA", str(tmp_path / "Roaming"))
    assert models.models_dir() == tmp_path / "Local" / "StreamCut" / "models"
    old = tmp_path / "Roaming" / "StreamCut" / "models" / "whisper-small"
    old.mkdir(parents=True)
    (old / DONE_MARKER).write_text("ok")
    assert models.model_path("whisper-small") == old  # no second 480 MB download after the update
    assert models.is_installed("whisper-small")


def test_bundled_models_are_small_and_whisper_is_downloaded():
    assert "whisper-small" not in models.BUNDLED_MODELS
    for mid in models.BUNDLED_MODELS:
        assert models.CATALOG[mid].approx_bytes < 200_000_000
    for spec in models.CATALOG.values():  # every file pinned to a revision and a hash
        for url, _name, sha in spec.files:
            assert len(sha) == 64 and "/resolve/main/" not in url


def test_transfer_meter_speed_and_time_left():
    now = [0.0]
    meter = TransferMeter(clock=lambda: now[0])
    assert meter.update(5_000_000, 10_000_000) == (None, None)  # resumed at 5 MB: no instant speed
    now[0] = 2.0
    speed, eta = meter.update(7_000_000, 10_000_000)
    assert speed == pytest.approx(1_000_000)
    assert eta == pytest.approx(3.0)


def test_file_sha256_streams(tmp_path: Path):
    f = tmp_path / "f"
    f.write_bytes(PAYLOAD)
    assert models.file_sha256(f) == hashlib.sha256(PAYLOAD).hexdigest()
