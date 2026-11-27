"""Engine paths and tunables. Env overrides are mainly for tests and debugging."""

from __future__ import annotations

import os
import sys
from pathlib import Path


def default_projects_dir() -> Path:
    """~/Videos/StreamCut/проекты (override: STREAMCUT_PROJECTS_DIR)."""
    env = os.environ.get("STREAMCUT_PROJECTS_DIR")
    if env:
        return Path(env)
    return videos_dir() / "StreamCut" / "проекты"


def videos_dir() -> Path:
    """The OS "Videos" folder: ~/Videos on Windows / Linux, ~/Movies on macOS."""
    return Path.home() / ("Movies" if sys.platform == "darwin" else "Videos")


# Whisper input: 16 kHz mono PCM s16le -> 32 000 bytes per second.
AUDIO_SAMPLE_RATE = 16_000
AUDIO_BYTES_PER_SECOND = AUDIO_SAMPLE_RATE * 2

# Supported local video containers (keep in sync with shared/src/index.ts).
VIDEO_EXTENSIONS = (".mp4", ".mov", ".mkv", ".webm", ".avi", ".ts", ".m2ts", ".flv")

# Bitrate guess when a platform does not report the file size (6 Mbit/s).
FALLBACK_BITRATE_BPS = 6_000_000
