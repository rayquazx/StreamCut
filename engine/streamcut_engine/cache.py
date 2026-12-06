"""Regenerable cache (preview frames, editor proxies, thumbnails, ASS files, face tracks).

By default it lives inside each project (<project>/analysis/<kind>); Settings can move it to a
shared folder (<cache dir>/<project id>/<kind>). Analysis results are never cache: they stay in
the project and are not touched by «Очистить кэш». Their shared copies between projects
(analysis.cache.SharedResults, keyed by the audio's content) are: clearing them only means the
next import of the same VOD is analysed again.
"""

from __future__ import annotations

import shutil
import threading
from pathlib import Path

from .schemas import Project

KINDS = ("previews", "proxies", "thumbs", "subs", "crops")
CLEARABLE = ("previews", "proxies", "thumbs", "subs")  # crops: cheap to keep, costly to redo

_lock = threading.Lock()
_shared: Path | None = None


def configure(shared: Path | None) -> None:
    global _shared
    with _lock:
        _shared = shared


def shared_dir() -> Path | None:
    return _shared


def project_cache(p: Project, kind: str) -> Path:
    if _shared is not None:
        return _shared / p.id / kind
    return Path(p.dir) / "analysis" / kind


def _dirs(projects_root: Path) -> list[Path]:
    out: list[Path] = []
    if _shared is not None:
        if _shared.is_dir():
            out += [d / k for d in _shared.iterdir() if d.is_dir() for k in KINDS]
    elif projects_root.is_dir():
        out += [d / "analysis" / k for d in projects_root.iterdir() if d.is_dir() for k in KINDS]
    return [d for d in out if d.is_dir()]


def _shared_results() -> list[Path]:
    from .analysis.cache import shared_root

    root = shared_root()
    return [root] if root.is_dir() else []


def size(projects_root: Path) -> tuple[int, int]:
    total = files = 0
    for d in _dirs(projects_root) + _shared_results():
        for f in d.rglob("*"):
            if f.is_file():
                try:
                    total += f.stat().st_size
                    files += 1
                except OSError:
                    pass
    return total, files


def clear(projects_root: Path) -> int:
    """Delete regenerable files; returns freed bytes. Files in use (a playing proxy) are skipped."""
    freed = 0
    for d in [x for x in _dirs(projects_root) if x.name in CLEARABLE] + _shared_results():
        for f in d.rglob("*"):
            if f.is_file():
                try:
                    n = f.stat().st_size
                    f.unlink()
                    freed += n
                except OSError:
                    pass
    return freed


def move_tree(src: Path, dst: Path) -> None:
    """Move a folder's content into another (same drive: rename; otherwise copy + delete)."""
    dst.mkdir(parents=True, exist_ok=True)
    if not src.is_dir():
        return
    for item in src.iterdir():
        target = dst / item.name
        if target.exists():
            if item.is_dir() and target.is_dir():
                move_tree(item, target)
                shutil.rmtree(item, ignore_errors=True)
            continue  # never overwrite the user's files in the destination
        shutil.move(str(item), str(target))


def move_tree_file(src: Path, dst: Path) -> None:
    dst.parent.mkdir(parents=True, exist_ok=True)
    shutil.move(str(src), str(dst))
