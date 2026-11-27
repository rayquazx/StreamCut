"""Change the projects / cache / export folder, optionally moving the existing data (a task)."""

from __future__ import annotations

import logging
import threading
from pathlib import Path
from typing import Any

from . import cache
from .config import default_projects_dir
from .errors import EngineError
from .schemas import MoveRequest
from .settings import default_export_dir
from .tasks import JobFn, ProgressFn, ThreadProgress, run_in_thread

log = logging.getLogger(__name__)


def _same(a: Path | None, b: Path | None) -> bool:
    if a is None or b is None:
        return a is b
    try:
        return a.resolve() == b.resolve()
    except OSError:
        return str(a) == str(b)


def change_folder_job(app: Any, body: MoveRequest) -> JobFn:
    store = app.state.settings

    async def job(progress: ProgressFn) -> None:
        cur = store.current
        new: Path | None = Path(body.path) if body.path else None
        if body.kind == "projects":
            old, target = store.projects_dir(), new or default_projects_dir()
        elif body.kind == "export":
            old, target = store.export_dir(), new or default_export_dir()
        else:
            old, target = cache.shared_dir(), new  # None = back into the projects
        if new is not None and new.exists() and not new.is_dir():
            raise EngineError("invalid_folder", f"{new} is not a folder", 400)
        bridge = ThreadProgress(progress)

        def move(cancel: threading.Event) -> None:
            if body.kind == "cache":
                _move_cache(Path(app.state.projects.root), old, target, cancel, bridge)
            elif old is not None and target is not None and old.is_dir() and not _same(old, target):
                items = list(old.iterdir())
                target.mkdir(parents=True, exist_ok=True)
                for i, item in enumerate(items):
                    if cancel.is_set():
                        return
                    dst = target / item.name
                    if item.is_dir():
                        cache.move_tree(item, dst)
                        if item.exists() and not any(item.iterdir()):
                            item.rmdir()
                    elif not dst.exists():  # never overwrite the user's files in the destination
                        cache.move_tree_file(item, dst)
                    bridge((i + 1) / max(len(items), 1), item.name)

        if body.move:
            await run_in_thread(move)
        patch = {"projects": "projects_dir", "export": "export_dir", "cache": "cache_dir"}[body.kind]
        store.put(cur.model_copy(update={patch: str(new) if new else None}))
        log.info("%s folder -> %s (moved: %s)", body.kind, target, body.move)
        progress(1.0, str(target or ""))

    return job


def _move_cache(projects_root: Path, old_shared: Path | None, new_shared: Path | None,
                cancel: threading.Event, bridge: ThreadProgress) -> None:
    """Cache kinds of every project from the old place (shared folder or inside projects) to the new one."""
    projects = [d for d in projects_root.iterdir() if d.is_dir()] if projects_root.is_dir() else []
    for i, proj in enumerate(projects):
        if cancel.is_set():
            return
        for kind in cache.KINDS:
            src = (old_shared / proj.name / kind) if old_shared else (proj / "analysis" / kind)
            dst = (new_shared / proj.name / kind) if new_shared else (proj / "analysis" / kind)
            if src.is_dir() and not _same(src, dst):
                cache.move_tree(src, dst)
                try:
                    src.rmdir()
                except OSError:
                    pass
        bridge((i + 1) / max(len(projects), 1), proj.name)
