"""External tool status and the in-app yt-dlp updater."""

from __future__ import annotations

import logging
import subprocess
import sys
import threading
from collections import deque
from pathlib import Path

from .errors import EngineError
from .media.tools import NO_WINDOW, find_tool, tool_version
from .schemas import ToolInfo, ToolsStatus
from .source.ytdlp import ytdlp_version
from .tasks import ProgressFn, run_in_thread

log = logging.getLogger(__name__)

YTDLP_REQUIREMENT = "yt-dlp[default]"


def tools_status(projects_dir: Path) -> ToolsStatus:
    def info(name: str) -> ToolInfo:
        path = find_tool(name)
        return ToolInfo(available=path is not None, path=path, version=tool_version(path) if path else None)

    version = ytdlp_version()
    return ToolsStatus(
        ffmpeg=info("ffmpeg"),
        ffprobe=info("ffprobe"),
        ytdlp=ToolInfo(available=version is not None, version=version),
        projects_dir=str(projects_dir),
    )


def _pip_upgrade(cancel: threading.Event) -> str:
    cmd = [sys.executable, "-m", "pip", "install", "--upgrade", "--disable-pip-version-check", YTDLP_REQUIREMENT]
    proc = subprocess.Popen(
        cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
        encoding="utf-8", errors="replace", creationflags=NO_WINDOW,
    )
    tail: deque[str] = deque(maxlen=15)
    reader = threading.Thread(target=lambda: tail.extend(proc.stdout or []), daemon=True)
    reader.start()
    while proc.poll() is None:
        if cancel.wait(0.3):
            proc.kill()
            proc.wait()
            raise InterruptedError("cancelled")
    reader.join(timeout=2)
    if proc.returncode != 0:
        raise EngineError("ytdlp_update_failed", "".join(tail).strip()[-800:], 500)
    # The running engine still has the old module loaded: ask the new one.
    out = subprocess.run(
        [sys.executable, "-c", "import yt_dlp.version as v; print(v.__version__)"],
        capture_output=True, text=True, timeout=60, creationflags=NO_WINDOW,
    )
    return out.stdout.strip() or "?"


async def ytdlp_update_job(progress: ProgressFn) -> None:
    before = ytdlp_version()
    progress(0.1, before or "", stage="update")
    new_version = await run_in_thread(_pip_upgrade)
    log.info("yt-dlp updated: %s -> %s", before, new_version)
    # stage tells the UI whether an engine restart is needed to load it.
    progress(1.0, new_version, stage="restart_required" if new_version != before else "up_to_date")
