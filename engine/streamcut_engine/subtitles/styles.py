"""Subtitle styles from config/subtitle_styles.yaml and the bundled fonts."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

from ..analysis.config import load_yaml
from ..errors import EngineError
from ..schemas import FontInfo, StyleOverrides, SubtitleStyle

STYLES_FILE = "subtitle_styles.yaml"


def fonts_dir() -> Path:
    env = os.environ.get("STREAMCUT_FONTS_DIR")
    return Path(env) if env else Path(__file__).resolve().parents[2] / "assets" / "fonts"


def config() -> dict[str, Any]:
    return load_yaml(STYLES_FILE)


def defaults() -> dict[str, Any]:
    return dict(config().get("defaults") or {})


def list_styles() -> list[SubtitleStyle]:
    return [SubtitleStyle(**s) for s in config().get("styles") or []]


def get_style(style_id: str | None) -> SubtitleStyle:
    styles = list_styles()
    if not styles:
        raise EngineError("config_invalid", "No subtitle styles configured", 500)
    wanted = style_id or defaults().get("style")
    return next((s for s in styles if s.id == wanted), styles[0])


def effective_style(style_id: str | None, overrides: StyleOverrides | None) -> SubtitleStyle:
    style = get_style(style_id)
    if overrides is None:
        return style
    patch = {k: v for k, v in overrides.model_dump().items() if v is not None}
    return style.model_copy(update=patch)


def _font_name(path: Path) -> str:
    """Full font name (name id 4) from the TrueType name table, without extra dependencies."""
    import struct

    data = path.read_bytes()
    (num,) = struct.unpack(">H", data[4:6])
    for i in range(num):
        tag, _, off, _ = struct.unpack(">4sIII", data[12 + 16 * i : 28 + 16 * i])
        if tag != b"name":
            continue
        _, count, storage = struct.unpack(">HHH", data[off : off + 6])
        found: dict[int, str] = {}
        for j in range(count):
            pid, _, _, nid, length, o = struct.unpack(">6H", data[off + 6 + 12 * j : off + 18 + 12 * j])
            if pid == 3 and nid in (1, 4):
                raw = data[off + storage + o : off + storage + o + length]
                found[nid] = raw.decode("utf-16-be", errors="replace")
        return found.get(4) or found.get(1) or path.stem
    return path.stem


def list_fonts() -> list[FontInfo]:
    folder = fonts_dir()
    out = []
    for f in sorted(folder.glob("*.ttf")) + sorted(folder.glob("*.otf")):
        out.append(FontInfo(name=_font_name(f), file=f.name))
    return out


def font_path(name: str) -> Path:
    path = fonts_dir() / Path(name).name
    if path.suffix.lower() not in (".ttf", ".otf") or not path.is_file():
        raise EngineError("asset_not_found", f"Font {name} not found", 404)
    return path
