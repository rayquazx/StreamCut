"""Local ML models: catalog, resumable download with progress, install checks.

Models live in <data dir>/models (Windows: %APPDATA%/StreamCut/models,
macOS: ~/Library/Application Support/StreamCut/models), override with
STREAMCUT_MODELS_DIR. Nothing is downloaded until an analysis needs it.
"""

from __future__ import annotations

import hashlib
import logging
import os
import shutil
import sys
import threading
import urllib.error
import urllib.request
import zipfile
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from ..errors import EngineError
from ..media.ffmpeg import Cancelled

log = logging.getLogger(__name__)

HF = "https://huggingface.co/{repo}/resolve/main/{file}"
ProgressCb = Callable[[int, int | None], None]  # downloaded, total


@dataclass(frozen=True)
class ModelSpec:
    id: str
    kind: str  # whisper | events | sentiment
    approx_bytes: int
    files: tuple[tuple[str, str], ...]  # (url, relative destination)
    sha256: str | None = None  # for single-archive downloads
    archive: bool = False


def _hf(repo: str, *files: str) -> tuple[tuple[str, str], ...]:
    return tuple((HF.format(repo=repo, file=f), f.split("/")[-1]) for f in files)


CATALOG: dict[str, ModelSpec] = {
    "whisper-small": ModelSpec(
        "whisper-small", "whisper", 486_000_000,
        _hf("Systran/faster-whisper-small", "config.json", "tokenizer.json", "vocabulary.txt", "model.bin"),
    ),
    "whisper-medium": ModelSpec(
        "whisper-medium", "whisper", 1_530_000_000,
        _hf("Systran/faster-whisper-medium", "config.json", "tokenizer.json", "vocabulary.txt", "model.bin"),
    ),
    "yamnet": ModelSpec(
        "yamnet", "events", 13_900_000,
        (("https://qaihub-public-assets.s3.us-west-2.amazonaws.com/qai-hub-models/models/yamnet/releases/v0.67.0/yamnet-onnx-float.zip", "yamnet.zip"),),
        sha256="d98487ee0b33a51cf33f93ca1514338db10b4fed70293ad373f058ffd3698cbf",
        archive=True,
    ),
    "yunet": ModelSpec(
        "yunet", "faces", 232_589,
        (("https://github.com/opencv/opencv_zoo/raw/main/models/face_detection_yunet/face_detection_yunet_2023mar.onnx", "yunet.onnx"),),
        sha256="8f2383e4dd3cfbb4553ea8718107fc0423210dc964f9f4280604804ed2552fa4",
    ),
    "sentiment": ModelSpec(
        "sentiment", "sentiment", 140_000_000,
        _hf(
            "Xenova/distilbert-base-multilingual-cased-sentiments-student",
            "config.json", "tokenizer.json", "onnx/model_int8.onnx",
        ),
    ),
}

DONE_MARKER = ".complete"


def data_dir() -> Path:
    env = os.environ.get("STREAMCUT_DATA_DIR")  # separate profile (tests, portable use), set by the app too
    if env:
        return Path(env)
    if sys.platform == "win32":
        return Path(os.environ.get("APPDATA", Path.home() / "AppData" / "Roaming")) / "StreamCut"
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / "StreamCut"
    return Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local" / "share")) / "StreamCut"


def models_dir() -> Path:
    env = os.environ.get("STREAMCUT_MODELS_DIR")
    return Path(env) if env else data_dir() / "models"


def bundled_dir() -> Path | None:
    """Read-only models shipped inside the installer (set by the app: STREAMCUT_BUNDLED_MODELS_DIR)."""
    env = os.environ.get("STREAMCUT_BUNDLED_MODELS_DIR")
    return Path(env) if env else None


def _user_path(model_id: str) -> Path:
    return models_dir() / model_id


def model_path(model_id: str) -> Path:
    """The installer's copy if it is complete, else the user's download folder."""
    bundled = bundled_dir()
    if bundled is not None and (bundled / model_id / DONE_MARKER).is_file():
        return bundled / model_id
    return _user_path(model_id)


def is_installed(model_id: str) -> bool:
    return (model_path(model_id) / DONE_MARKER).is_file()


def _download(url: str, dst: Path, cancel: threading.Event, on_chunk: Callable[[int, int | None], None]) -> None:
    """Resumable HTTP download into dst (via dst.part)."""
    part = dst.with_name(dst.name + ".part")
    have = part.stat().st_size if part.is_file() else 0
    req = urllib.request.Request(url, headers={"User-Agent": "StreamCut", **({"Range": f"bytes={have}-"} if have else {})})
    try:
        resp = urllib.request.urlopen(req, timeout=30)  # noqa: S310 - fixed https catalog URLs
    except urllib.error.HTTPError as exc:
        if exc.code == 416 and have:  # already complete
            os.replace(part, dst)
            return
        raise
    with resp:
        if have and resp.status != 206:
            have = 0  # server ignored Range: start over
        length = resp.headers.get("Content-Length")
        total = have + int(length) if length else None
        with open(part, "ab" if have else "wb") as fh:
            done = have
            on_chunk(done, total)
            while chunk := resp.read(1 << 20):
                if cancel.is_set():
                    raise Cancelled()
                fh.write(chunk)
                done += len(chunk)
                on_chunk(done, total)
    os.replace(part, dst)


def ensure_model(model_id: str, cancel: threading.Event, on_progress: ProgressCb | None = None) -> Path:
    """Download (or resume) a catalog model; returns its folder."""
    spec = CATALOG[model_id]
    if is_installed(model_id):
        return model_path(model_id)
    folder = _user_path(model_id)  # downloads never go into the (read-only) installer folder
    folder.mkdir(parents=True, exist_ok=True)
    free = shutil.disk_usage(folder).free
    if free < spec.approx_bytes * 1.2:
        raise EngineError(
            "disk_full", f"Not enough space for model {model_id}", 507,
            params={"need_bytes": int(spec.approx_bytes * 1.2), "free_bytes": free},
        )
    finished = 0
    log.info("downloading model %s -> %s", model_id, folder)
    try:
        for url, name in spec.files:
            dst = folder / name
            if dst.is_file():
                finished += dst.stat().st_size
                continue

            def chunk(done: int, total: int | None, base: int = finished) -> None:
                if on_progress:
                    on_progress(base + done, max(spec.approx_bytes, base + (total or 0)))

            _download(url, dst, cancel, chunk)
            finished += dst.stat().st_size
    except (urllib.error.URLError, OSError) as exc:
        if isinstance(exc, Cancelled):
            raise
        raise EngineError("model_download_failed", f"Cannot download {model_id}: {exc}", 503, params={"model": model_id}) from exc

    if spec.sha256 and not spec.archive:
        single = folder / spec.files[0][1]
        if hashlib.sha256(single.read_bytes()).hexdigest() != spec.sha256:
            single.unlink(missing_ok=True)
            raise EngineError("model_download_failed", f"Checksum mismatch for {model_id}", 503, params={"model": model_id})
    if spec.archive:
        archive = folder / spec.files[0][1]
        if spec.sha256 and hashlib.sha256(archive.read_bytes()).hexdigest() != spec.sha256:
            archive.unlink(missing_ok=True)
            raise EngineError("model_download_failed", f"Checksum mismatch for {model_id}", 503, params={"model": model_id})
        with zipfile.ZipFile(archive) as zf:
            for member in zf.infolist():
                name = Path(member.filename).name
                if member.is_dir() or not name:
                    continue
                with zf.open(member) as src, open(folder / name, "wb") as out:  # flatten, no path traversal
                    shutil.copyfileobj(src, out)
        archive.unlink()
    (folder / DONE_MARKER).write_text("ok", encoding="utf-8")
    log.info("model %s ready", model_id)
    return folder
