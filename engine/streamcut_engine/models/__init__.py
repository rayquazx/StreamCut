"""Local ML models: catalog, resumable download with progress, integrity checks.

Downloads go to %LOCALAPPDATA%/StreamCut/models on Windows (large machine-local files do not
belong in the roaming profile), <data dir>/models elsewhere; override with STREAMCUT_MODELS_DIR.
Read-only copies: the installer's folder (STREAMCUT_BUNDLED_MODELS_DIR) and, on Windows, the
2.0.0-beta.1 location %APPDATA%/StreamCut/models. Every file is pinned (fixed revision URL) and
checked against its sha256; a corrupt file is deleted so the next attempt downloads it again.
"""

from __future__ import annotations

import hashlib
import logging
import os
import shutil
import sys
import threading
import time
import urllib.error
import urllib.request
import zipfile
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from ..errors import EngineError
from ..media.ffmpeg import Cancelled

log = logging.getLogger(__name__)

HF = "https://huggingface.co/{repo}/resolve/{rev}/{file}"
ProgressCb = Callable[[int, int | None], None]  # downloaded, total


@dataclass(frozen=True)
class ModelSpec:
    id: str
    kind: str  # whisper | events | sentiment | faces
    approx_bytes: int
    files: tuple[tuple[str, str, str], ...]  # (url, relative destination, sha256)
    archive: bool = False  # single zip: checked, then unpacked into the folder
    extract: tuple[str, ...] = ()  # archive: only these file names (default: everything)
    unpacked_bytes: int = 0  # archive: extra disk space while unpacking


def _hf(repo: str, rev: str, *files: tuple[str, str]) -> tuple[tuple[str, str, str], ...]:
    """Hugging Face files at a fixed revision: (path in repo, sha256)."""
    return tuple((HF.format(repo=repo, rev=rev, file=f), f.split("/")[-1], sha) for f, sha in files)


_WHISPER_VOCAB = ("vocabulary.txt", "34ce3fe1c5041027b3f8d42912270993f986dbc4bb34cf27f951e34a1e453913")
_WHISPER_TOKENIZER = ("tokenizer.json", "fb7b63191e9bb045082c79fd742a3106a12c99513ab30df4a0d47fa6cb6fd0ab")

CATALOG: dict[str, ModelSpec] = {
    "whisper-small": ModelSpec(
        "whisper-small", "whisper", 486_000_000,
        _hf(
            "Systran/faster-whisper-small", "536b0662742c02347bc0e980a01041f333bce120",
            ("config.json", "b55496ac7940a7ae47d2c01eab40edfd8701feec1229d9cce3b40014383fb828"),
            _WHISPER_TOKENIZER, _WHISPER_VOCAB,
            ("model.bin", "3e305921506d8872816023e4c273e75d2419fb89b24da97b4fe7bce14170d671"),
        ),
    ),
    "whisper-medium": ModelSpec(
        "whisper-medium", "whisper", 1_530_000_000,
        _hf(
            "Systran/faster-whisper-medium", "08e178d48790749d25932bbc082711ddcfdfbc4f",
            ("config.json", "3622a2ddc41ec0e0fd4e68c13c6830f03b90c38d89aaad184de02c8c642cf807"),
            _WHISPER_TOKENIZER, _WHISPER_VOCAB,
            ("model.bin", "9b45e1009dcc4ab601eff815b61d80e60ce3fd8c74c1a14f4a282258286b51ae"),
        ),
    ),
    "whisper-turbo": ModelSpec(  # large-v3-turbo: near-medium speed on a GPU, much more accurate than small
        "whisper-turbo", "whisper", 1_622_000_000,
        _hf(
            "mobiuslabsgmbh/faster-whisper-large-v3-turbo", "0a363e9161cbc7ed1431c9597a8ceaf0c4f78fcf",
            ("config.json", "b0253ea6c0d3bea6b1e19e91a02acfd3b53f4467362efcb5a3e6b16c9b3a9b7e"),
            ("preprocessor_config.json", "7ccc62c6f2765af1f3b46c00c9b5894426835a05021c8b9c01eecb6dfb542711"),
            ("tokenizer.json", "297b13372ac43916285644fb9687add3cc62ee2a1adb60da3dc25cc94c1871fd"),
            ("vocabulary.json", "c69260f2ab26d659b7c398f9a2b2b48ed0df16c3b47d7326782fd9cba71690c1"),
            ("model.bin", "e76620f83d5f5b69efd3d87e3dc180c1bd21df9fbebacfd4335e5e1efcc018da"),
        ),
    ),
    "yamnet": ModelSpec(
        "yamnet", "events", 13_900_000,
        (("https://qaihub-public-assets.s3.us-west-2.amazonaws.com/qai-hub-models/models/yamnet/releases/v0.67.0/yamnet-onnx-float.zip",
          "yamnet.zip", "d98487ee0b33a51cf33f93ca1514338db10b4fed70293ad373f058ffd3698cbf"),),
        archive=True,
    ),
    "yunet": ModelSpec(
        "yunet", "faces", 232_589,
        (("https://github.com/opencv/opencv_zoo/raw/main/models/face_detection_yunet/face_detection_yunet_2023mar.onnx",
          "yunet.onnx", "8f2383e4dd3cfbb4553ea8718107fc0423210dc964f9f4280604804ed2552fa4"),),
    ),
    "sentiment": ModelSpec(
        "sentiment", "sentiment", 140_000_000,
        _hf(
            "Xenova/distilbert-base-multilingual-cased-sentiments-student", "9d9ac661fd7b0b48535a1fc99b20ae6947629e65",
            ("config.json", "89c0158e3725d30d852258638c64057228ff93d676f2c3e22ac20025a89653c7"),
            ("tokenizer.json", "a4a4fa4b10a2a40361529954532f10257fda53cb22177554a862bcc661b7e4d8"),
            ("onnx/model_int8.onnx", "9570fdd726d952dbaf559ba0b9f38a523554f08a8038d62d9263a90dcbb3cd3e"),
        ),
    ),
    # NVIDIA cuBLAS 12.9 for Whisper on the GPU (Windows; see models/cuda.py). A wheel is a zip.
    "cuda-runtime": ModelSpec(
        "cuda-runtime", "cuda", 553_162_896,
        (("https://files.pythonhosted.org/packages/20/e2/fc9a0e985249d873150276d5afb02e39a66817fedbf1a385724393e505ed/"
          "nvidia_cublas_cu12-12.9.2.10-py3-none-win_amd64.whl",
          "cublas.whl", "623f43027d40d44ceadf0043f002bd25cf353e8f13ce90b9a87057019f560661"),),
        archive=True, extract=("cublas64_12.dll", "cublasLt64_12.dll"), unpacked_bytes=770_000_000,
    ),
}

# Small enough to ship inside the installer (< 200 MB); whisper is downloaded on first launch.
BUNDLED_MODELS = ("sentiment", "yamnet", "yunet")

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
    """Where downloads go."""
    env = os.environ.get("STREAMCUT_MODELS_DIR")
    if env:
        return Path(env)
    if sys.platform == "win32" and not os.environ.get("STREAMCUT_DATA_DIR"):
        local = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
        return Path(local) / "StreamCut" / "models"
    return data_dir() / "models"


def legacy_dir() -> Path | None:
    """2.0.0-beta.1 kept downloads in %APPDATA%/StreamCut/models: still used, never written."""
    if sys.platform != "win32" or os.environ.get("STREAMCUT_MODELS_DIR") or os.environ.get("STREAMCUT_DATA_DIR"):
        return None
    legacy = data_dir() / "models"
    return None if legacy == models_dir() else legacy


def bundled_dir() -> Path | None:
    """Read-only models shipped inside the installer (set by the app: STREAMCUT_BUNDLED_MODELS_DIR)."""
    env = os.environ.get("STREAMCUT_BUNDLED_MODELS_DIR")
    return Path(env) if env else None


def _user_path(model_id: str) -> Path:
    return models_dir() / model_id


def model_path(model_id: str) -> Path:
    """First complete copy: installer folder, downloads, beta.1 folder; else the download folder."""
    user = _user_path(model_id)
    for root in (bundled_dir(), None, legacy_dir()):
        folder = user if root is None else root / model_id
        if (folder / DONE_MARKER).is_file():
            return folder
    return user


class TransferMeter:
    """Smoothed download speed and time left (bytes since the start of this attempt, so a resume
    does not count the bytes already on disk as instant speed)."""

    def __init__(self, clock: Callable[[], float] = time.monotonic, window_s: float = 1.0) -> None:
        self._clock = clock
        self._window = window_s
        self._last: tuple[float, int] | None = None
        self.speed: float | None = None

    def update(self, done: int, total: int | None) -> tuple[float | None, float | None]:
        now = self._clock()
        if self._last is None:
            self._last = (now, done)
        else:
            t0, d0 = self._last
            if now - t0 >= self._window:
                current = (done - d0) / (now - t0)
                self.speed = current if self.speed is None else 0.7 * self.speed + 0.3 * current
                self._last = (now, done)
        eta = (total - done) / self.speed if self.speed and total and total > done else None
        return self.speed, eta


def file_sha256(path: Path) -> str:
    """Streaming hash: a 1.5 GB model must not be read into memory."""
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        while chunk := fh.read(1 << 20):
            h.update(chunk)
    return h.hexdigest()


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
    need = int((spec.approx_bytes + spec.unpacked_bytes) * 1.2)
    if free < need:
        raise EngineError(
            "disk_full", f"Not enough space for model {model_id}", 507,
            params={"need_bytes": need, "free_bytes": free},
        )
    finished = 0
    log.info("downloading model %s -> %s", model_id, folder)
    try:
        for url, name, sha in spec.files:
            dst = folder / name
            if not dst.is_file():

                def chunk(done: int, total: int | None, base: int = finished) -> None:
                    if on_progress:
                        on_progress(base + done, max(spec.approx_bytes, base + (total or 0)))

                _download(url, dst, cancel, chunk)
            # every file, also one left from an earlier run: a broken resume must not be marked complete
            if file_sha256(dst) != sha:
                dst.unlink(missing_ok=True)
                log.warning("model %s: checksum mismatch for %s, deleted", model_id, name)
                raise EngineError(
                    "model_corrupt", f"Checksum mismatch for {model_id}/{name}", 503, params={"model": model_id},
                )
            finished += dst.stat().st_size
    except (urllib.error.URLError, OSError) as exc:
        if isinstance(exc, Cancelled):
            raise
        raise EngineError("model_download_failed", f"Cannot download {model_id}: {exc}", 503, params={"model": model_id}) from exc

    if spec.archive:
        archive = folder / spec.files[0][1]
        with zipfile.ZipFile(archive) as zf:
            for member in zf.infolist():
                name = Path(member.filename).name
                if member.is_dir() or not name or (spec.extract and name not in spec.extract):
                    continue
                with zf.open(member) as src, open(folder / name, "wb") as out:  # flatten, no path traversal
                    shutil.copyfileobj(src, out)
        archive.unlink()
    (folder / DONE_MARKER).write_text("ok", encoding="utf-8")
    log.info("model %s ready", model_id)
    return folder
