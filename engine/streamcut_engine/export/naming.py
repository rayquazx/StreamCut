"""File names from a template: {номер}_{тема} -> 01_Бужи_погнали.mp4 (safe on Windows and macOS)."""

from __future__ import annotations

import re
import time
from pathlib import Path

_FORBIDDEN = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
_KEEP = re.compile(r"[^\w\s\-.()]+", re.UNICODE)  # punctuation that only clutters names
_SPACES = re.compile(r"\s+")
_RESERVED = {"con", "prn", "aux", "nul", *(f"com{i}" for i in range(1, 10)), *(f"lpt{i}" for i in range(1, 10))}

VARS = {
    "номер": "n", "тема": "title", "категория": "category", "проект": "project", "дата": "date", "площадка": "platform",
    "n": "n", "title": "title", "category": "category", "project": "project", "date": "date", "platform": "platform",
}


def clean(text: str, max_len: int = 60) -> str:
    text = text.replace("«", "").replace("»", "").replace("“", "").replace("”", "")
    text = _FORBIDDEN.sub(" ", text)
    text = _KEEP.sub("", text)
    text = _SPACES.sub("_", text.strip())
    text = text.strip("._ ")
    return text[:max_len].rstrip("._ ")


def render_name(template: str, *, index: int, title: str, category: str, project: str, ext: str,
                platform: str = "") -> str:
    values = {
        "n": f"{index:02d}", "title": clean(title) or "clip", "category": clean(category, 20),
        "project": clean(project, 40), "date": time.strftime("%Y-%m-%d"), "platform": clean(platform, 30),
    }

    def sub(m: re.Match[str]) -> str:
        key = VARS.get(m.group(1).lower())
        return values[key] if key else m.group(0)

    stem = re.sub(r"\{([^{}]+)\}", sub, template.strip())
    stem = re.sub(rf"\.{re.escape(ext)}$", "", stem, flags=re.IGNORECASE)  # the user may type the extension
    stem = _FORBIDDEN.sub("_", stem).strip(" .") or f"{index:02d}"
    if stem.lower() in _RESERVED:
        stem = f"_{stem}"
    return f"{stem[:150]}.{ext}"


def unique_path(folder: Path, name: str, taken: set[str] | None = None) -> Path:
    """Never overwrite: «name (2).mp4», «name (3).mp4»… (also unique within one batch)."""
    taken = taken if taken is not None else set()
    path = folder / name
    stem, suffix = path.stem, path.suffix
    n = 2
    while path.exists() or path.name.lower() in taken:
        path = folder / f"{stem} ({n}){suffix}"
        n += 1
    taken.add(path.name.lower())
    return path
