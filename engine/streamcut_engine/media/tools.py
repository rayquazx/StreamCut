"""Locate external tools (ffmpeg / ffprobe).

Lookup order: STREAMCUT_FFMPEG / STREAMCUT_FFPROBE env -> PATH -> well-known
install locations (winget, Program Files, Homebrew). The well-known paths
matter because Electron started from an old shell may have a stale PATH.
Stage 7 will bundle ffmpeg with the installer.
"""

from __future__ import annotations

import functools
import os
import shutil
import subprocess
import sys
from pathlib import Path

from ..errors import EngineError

# Hide console windows for child processes on Windows.
NO_WINDOW = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0


def _candidates(name: str) -> list[Path]:
    exe = f"{name}.exe" if sys.platform == "win32" else name
    if sys.platform == "win32":
        local = Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData" / "Local"))
        winget = local / "Microsoft" / "WinGet"
        found = [winget / "Links" / exe]
        found += sorted((winget / "Packages").glob(f"*FFmpeg*/*/bin/{exe}"), reverse=True)
        for base in (os.environ.get("ProgramFiles"), "C:\\"):
            if base:
                found.append(Path(base) / "ffmpeg" / "bin" / exe)
        return found
    return [Path("/opt/homebrew/bin") / exe, Path("/usr/local/bin") / exe, Path("/usr/bin") / exe]


def find_tool(name: str) -> str | None:
    env = os.environ.get(f"STREAMCUT_{name.upper()}")
    if env and Path(env).is_file():
        return env
    on_path = shutil.which(name)
    if on_path:
        return on_path
    for candidate in _candidates(name):
        if candidate.is_file():
            return str(candidate)
    return None


def require_tool(name: str) -> str:
    path = find_tool(name)
    if path is None:
        raise EngineError(
            "ffmpeg_missing",
            f"{name} not found. Install ffmpeg (winget install Gyan.FFmpeg / brew install ffmpeg)",
            503,
            params={"tool": name},
        )
    return path


@functools.lru_cache(maxsize=8)
def tool_version(path: str) -> str | None:
    try:
        out = subprocess.run(
            [path, "-version"], capture_output=True, text=True, timeout=10, creationflags=NO_WINDOW
        ).stdout
    except (OSError, subprocess.SubprocessError):
        return None
    # "ffmpeg version 7.1-full_build-www.gyan.dev Copyright ..."
    parts = out.split()
    return parts[2] if len(parts) > 2 and parts[1] == "version" else None
