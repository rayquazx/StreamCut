"""Disk space checks (run BEFORE any download / extraction)."""

from __future__ import annotations

import shutil
from pathlib import Path

from .errors import EngineError

# Keep some headroom for temp files, merge output and the OS.
SAFETY_MARGIN_BYTES = 256 * 1024 * 1024
SAFETY_FACTOR = 1.05


def _existing_parent(path: Path) -> Path:
    path = path.absolute()
    while not path.exists() and path.parent != path:
        path = path.parent
    return path


def free_bytes(path: Path) -> int:
    return shutil.disk_usage(_existing_parent(path)).free


def required_with_margin(required_bytes: int) -> int:
    return int(max(required_bytes, 0) * SAFETY_FACTOR) + SAFETY_MARGIN_BYTES


def ensure_free_space(path: Path, required_bytes: int) -> None:
    """Raise EngineError('disk_full') if `path`'s drive can't fit `required_bytes`."""
    need = required_with_margin(required_bytes)
    free = free_bytes(path)
    if free < need:
        raise EngineError(
            "disk_full",
            f"Not enough disk space in {path}: need {need} bytes, free {free} bytes",
            507,
            params={"need_bytes": need, "free_bytes": free},
        )
