"""Subtitle styles from config/subtitle_styles.yaml and the bundled fonts."""

from __future__ import annotations

import json
import logging
import os
import threading
import time
from pathlib import Path
from typing import Any

from ..analysis.cache import write_json_atomic
from ..analysis.config import load_yaml
from ..errors import EngineError
from ..schemas import FontInfo, StyleOverrides, SubtitlePresetCreate, SubtitleStyle
from ..settings import settings_file

log = logging.getLogger(__name__)

STYLES_FILE = "subtitle_styles.yaml"
USER_PREFIX = "user-"
MAX_USER_PRESETS = 50
_presets_lock = threading.Lock()


def fonts_dir() -> Path:
    env = os.environ.get("STREAMCUT_FONTS_DIR")
    return Path(env) if env else Path(__file__).resolve().parents[2] / "assets" / "fonts"


def config() -> dict[str, Any]:
    return load_yaml(STYLES_FILE)


def defaults() -> dict[str, Any]:
    return dict(config().get("defaults") or {})


def builtin_styles() -> list[SubtitleStyle]:
    return [SubtitleStyle(**s) for s in config().get("styles") or []]


def presets_file() -> Path:
    """The user's own presets, shared by all projects (next to settings.json)."""
    env = os.environ.get("STREAMCUT_SUBTITLE_PRESETS_FILE")
    return Path(env) if env else settings_file().parent / "subtitle_presets.json"


def user_presets() -> list[SubtitleStyle]:
    path = presets_file()
    if not path.is_file():
        return []
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
        return [SubtitleStyle(**{**s, "user": True}) for s in raw.get("presets") or []]
    except (OSError, ValueError, TypeError) as exc:  # a broken file must not break the editor
        log.warning("subtitle presets unreadable (%s): %s", path, exc)
        return []


def list_styles() -> list[SubtitleStyle]:
    """Built-in styles, then the user's presets (both usable as style_id)."""
    return builtin_styles() + user_presets()


def save_preset(body: SubtitlePresetCreate) -> SubtitleStyle:
    if body.base not in {s.id for s in list_styles()}:
        raise EngineError("invalid_style", f"Unknown subtitle style {body.base}", 400)
    style = effective_style(body.base, body.overrides).model_copy(
        update={"id": f"{USER_PREFIX}{int(time.time() * 1000)}", "name": body.name.strip(), "user": True})
    with _presets_lock:
        presets = user_presets()
        if len(presets) >= MAX_USER_PRESETS:
            raise EngineError("too_many_presets", "Too many saved presets", 400, params={"max": MAX_USER_PRESETS})
        presets.append(style)
        _write_presets(presets)
    return style


def delete_preset(preset_id: str) -> None:
    with _presets_lock:
        presets = user_presets()
        kept = [s for s in presets if s.id != preset_id]
        if len(kept) == len(presets):
            raise EngineError("preset_not_found", f"Preset {preset_id} not found", 404)
        _write_presets(kept)


def _write_presets(presets: list[SubtitleStyle]) -> None:
    path = presets_file()
    path.parent.mkdir(parents=True, exist_ok=True)
    write_json_atomic(path, {"presets": [s.model_dump(mode="json", exclude={"user"}) for s in presets]})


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
