"""Per-step result cache: <project>/analysis/<step>.json with a fingerprint.

A step is skipped when its stored fingerprint matches the current one
(step version + relevant config + input content signatures + model).

Inputs are signed by content (content_sig), not by size + mtime: touching or copying a file
keeps the cache, and the same VOD in another project gets the same fingerprints. The costly
results (transcript, audio signals, AI verdicts) are also kept in a shared store keyed by the
audio's content (SharedResults), so a re-import of the same VOD reuses them.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import shutil
import threading
from pathlib import Path
from typing import Any

from .config import stable_hash

ANALYSIS_DIR = "analysis"


log = logging.getLogger(__name__)

SAMPLE_BYTES = 4 * 2**20  # big files: size + three 4 MB samples (start, middle, end)
FULL_HASH_MAX = 64 * 2**20  # smaller files (analysis JSON) are hashed whole
_sig_lock = threading.Lock()
_sig_memo: dict[tuple[str, int, int], str] = {}


def file_sig(path: Path | None) -> list[int] | None:
    """Size + mtime: only to recognise caches written before content signatures (see legacy fingerprints)."""
    if path is None or not path.is_file():
        return None
    st = path.stat()
    return [st.st_size, st.st_mtime_ns]


def content_sig(path: Path | None) -> str | None:
    """sha256 of the content (sampled for big media files); memoised while size and mtime stay the same."""
    if path is None or not path.is_file():
        return None
    st = path.stat()
    key = (str(path.resolve()), st.st_size, st.st_mtime_ns)
    with _sig_lock:
        hit = _sig_memo.get(key)
    if hit is not None:
        return hit
    h = hashlib.sha256()
    with path.open("rb") as fh:
        if st.st_size <= FULL_HASH_MAX:
            for block in iter(lambda: fh.read(2**20), b""):
                h.update(block)
        else:
            h.update(str(st.st_size).encode())
            for pos in (0, (st.st_size - SAMPLE_BYTES) // 2, st.st_size - SAMPLE_BYTES):
                fh.seek(pos)
                h.update(fh.read(SAMPLE_BYTES))
    sig = h.hexdigest()[:32]
    with _sig_lock:
        if len(_sig_memo) > 4096:
            _sig_memo.clear()
        _sig_memo[key] = sig
    return sig


def fingerprint(**parts: Any) -> str:
    return stable_hash(parts)


def write_json_atomic(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    os.replace(tmp, path)


class StepStore:
    def __init__(self, project_dir: Path) -> None:
        self.dir = project_dir / ANALYSIS_DIR

    def path(self, step: str) -> Path:
        return self.dir / f"{step}.json"

    def fingerprint_of(self, step: str) -> str | None:
        path = self.path(step)
        if not path.is_file():
            return None
        try:
            return json.loads(path.read_text(encoding="utf-8")).get("_meta", {}).get("fingerprint")
        except (OSError, ValueError):
            return None

    def is_done(self, step: str, fp: str) -> bool:
        return self.fingerprint_of(step) == fp

    def load(self, step: str) -> dict[str, Any]:
        return json.loads(self.path(step).read_text(encoding="utf-8"))

    def save(self, step: str, fp: str, data: dict[str, Any]) -> Path:
        path = self.path(step)
        write_json_atomic(path, {"_meta": {"fingerprint": fp, "step": step}, **data})
        return path


def shared_root() -> Path:
    env = os.environ.get("STREAMCUT_ANALYSIS_CACHE_DIR")
    if env:
        return Path(env)
    from .. import cache as regen

    if regen.shared_dir() is not None:
        return regen.shared_dir() / "_analysis"
    from ..models import data_dir

    return data_dir() / "analysis-cache"


class SharedResults:
    """Costly step results shared between projects: <root>/<audio content id>/<step>-<key>.json.

    A result copied from here is byte-identical to the one that was computed, so the project's
    own fingerprints (and those of the steps after it) come out the same."""

    def __init__(self, media_id: str | None, root: Path | None = None) -> None:
        self.media_id = media_id
        self.root = root or shared_root()

    def path(self, step: str, key: str) -> Path | None:
        if not self.media_id:
            return None
        return self.root / self.media_id / f"{step}-{key}.json"

    def fetch(self, step: str, key: str, dst: Path) -> bool:
        src = self.path(step, key)
        if src is None or not src.is_file():
            return False
        try:
            dst.parent.mkdir(parents=True, exist_ok=True)
            tmp = dst.with_suffix(dst.suffix + ".tmp")
            shutil.copyfile(src, tmp)
            os.replace(tmp, dst)
            log.info("analysis %s: reused from the shared cache (%s)", step, src.parent.name)
            return True
        except OSError as exc:
            log.warning("shared analysis cache unreadable (%s): %s", src, exc)
            return False

    def publish(self, step: str, key: str, src: Path) -> None:
        dst = self.path(step, key)
        if dst is None or not src.is_file():
            return
        try:
            dst.parent.mkdir(parents=True, exist_ok=True)
            tmp = dst.with_suffix(".tmp")
            shutil.copyfile(src, tmp)
            os.replace(tmp, dst)
        except OSError as exc:  # a full or read-only disk must not fail the analysis
            log.warning("shared analysis cache not written (%s): %s", dst, exc)
