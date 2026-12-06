"""Background library and banner assets.

Built-in backgrounds are described in engine/config/backgrounds.json; animated
ones are generated locally by ffmpeg on first use (no stock footage shipped).
User backgrounds are copied to <data dir>/assets/backgrounds/user/ (env
STREAMCUT_ASSETS_DIR overrides <data dir>/assets). Banners are copied into the
project folder (assets/), so a project stays self-contained.
"""

from __future__ import annotations

import json
import logging
import os
import re
import shutil
import subprocess
import threading
import time
from functools import lru_cache
from pathlib import Path
from typing import Any

from ..analysis.cache import write_json_atomic
from ..analysis.config import config_dir
from ..errors import EngineError
from ..media.ffmpeg import _run_ffmpeg, make_frame
from ..media.tools import NO_WINDOW, require_tool
from ..models import data_dir
from ..schemas import Background, BannerInfo
from .render import BackgroundInput

log = logging.getLogger(__name__)

IMAGE_EXT = {".png", ".jpg", ".jpeg", ".webp", ".bmp"}
VIDEO_EXT = {".mp4", ".mov", ".webm", ".mkv", ".m4v"}
LOOP_SECONDS = 8
_gen_lock = threading.Lock()


def assets_dir() -> Path:
    env = os.environ.get("STREAMCUT_ASSETS_DIR")
    return Path(env) if env else data_dir() / "assets"


def _catalog() -> dict[str, Any]:
    return json.loads((config_dir() / "backgrounds.json").read_text(encoding="utf-8"))


def _user_index() -> Path:
    return assets_dir() / "backgrounds" / "user" / "user.json"


def _user_entries() -> list[dict[str, Any]]:
    path = _user_index()
    if not path.is_file():
        return []
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []


def list_backgrounds() -> list[Background]:
    out = [Background(id=b["id"], name=b["name"], category=b["category"], kind=b["kind"], builtin=True) for b in _catalog()["builtin"]]
    out += [Background(id=u["id"], name=u["name"], category=u["category"], kind=u["kind"], builtin=False) for u in _user_entries()]
    return out


def categories() -> list[str]:
    return list(_catalog()["categories"])


def _builtin(bg_id: str) -> dict[str, Any] | None:
    return next((b for b in _catalog()["builtin"] if b["id"] == bg_id), None)


def _generated_path(bg_id: str) -> Path:
    return assets_dir() / "backgrounds" / "builtin" / f"{bg_id}.mp4"


def ensure_generated(entry: dict[str, Any], cancel: threading.Event) -> Path:
    """Render a lavfi background loop once (8 s, 540x960)."""
    dst = _generated_path(entry["id"])
    with _gen_lock:
        if dst.is_file():
            return dst
        dst.parent.mkdir(parents=True, exist_ok=True)
        tmp = dst.with_suffix(".tmp.mp4")
        _run_ffmpeg(
            ["-f", "lavfi", "-i", entry["lavfi"], "-t", str(LOOP_SECONDS), "-c:v", "libx264", "-preset", "veryfast",
             "-crf", "28", "-pix_fmt", "yuv420p", "-an", str(tmp)],
            None, cancel,
        )
        os.replace(tmp, dst)
        log.info("generated background %s", dst)
    return dst


def resolve(bg_id: str, cancel: threading.Event) -> BackgroundInput:
    entry = _builtin(bg_id)
    if entry is not None:
        if entry["kind"] == "lavfi":
            return BackgroundInput("video", ensure_generated(entry, cancel))
        if entry["kind"] == "color":
            return BackgroundInput("color", color=entry.get("color", "0x0b0b0f"))
        return BackgroundInput("blur")
    user = next((u for u in _user_entries() if u["id"] == bg_id), None)
    if user is None:
        return BackgroundInput("blur")  # unknown id (deleted file): safe fallback
    path = _user_index().parent / user["file"]
    if not path.is_file():
        return BackgroundInput("blur")
    return BackgroundInput(user["kind"], path)


def thumbnail(bg_id: str, cancel: threading.Event) -> Path:
    dst = assets_dir() / "backgrounds" / "thumbs" / f"{bg_id}.jpg"
    if dst.is_file():
        return dst
    bg = resolve(bg_id, cancel)
    if bg.kind == "blur":
        raise EngineError("no_thumbnail", "The blurred clip has no static thumbnail", 404)
    dst.parent.mkdir(parents=True, exist_ok=True)
    if bg.kind == "color":
        _run_ffmpeg(["-f", "lavfi", "-i", f"color=c={bg.color}:s=180x320", "-frames:v", "1", str(dst)], None, cancel)
    else:
        assert bg.path is not None
        make_frame(bg.path, dst, 1.0 if bg.kind == "video" else 0.0, 240, cancel)
    return dst


def _slug(name: str) -> str:
    return re.sub(r"[^\w-]+", "-", name.lower()).strip("-")[:40] or "bg"


def add_user_background(src: Path, name: str | None, category: str) -> Background:
    ext = src.suffix.lower()
    if not src.is_file():
        raise EngineError("file_not_found", f"File not found: {src}", 404, params={"path": str(src)})
    if ext not in IMAGE_EXT | VIDEO_EXT:
        raise EngineError("unsupported_format", f"Unsupported background type {ext}", 400, params={"ext": ext})
    if category not in categories():
        category = "custom"
    kind = "image" if ext in IMAGE_EXT else "video"
    folder = _user_index().parent
    folder.mkdir(parents=True, exist_ok=True)
    bg_id = f"user-{_slug(name or src.stem)}-{int(time.time())}"
    shutil.copy2(src, folder / f"{bg_id}{ext}")
    entries = _user_entries() + [{"id": bg_id, "name": name or src.stem, "category": category, "kind": kind, "file": f"{bg_id}{ext}"}]
    write_json_atomic(_user_index(), entries)
    return Background(id=bg_id, name=name or src.stem, category=category, kind=kind, builtin=False)


# --- banners ---------------------------------------------------------------------

ALPHA_FORMATS = ("rgba", "ya8", "ya16", "rgba64", "bgra", "argb", "abgr", "pal8")


@lru_cache(maxsize=64)
def _probe_image(path: str, mtime_ns: int) -> tuple[str, int, int, str]:
    out = subprocess.run(
        [require_tool("ffprobe"), "-v", "error", "-select_streams", "v:0",
         "-show_entries", "stream=codec_name,width,height,pix_fmt", "-of", "json", path],
        capture_output=True, text=True, creationflags=NO_WINDOW,
    )
    streams = json.loads(out.stdout or "{}").get("streams") or []
    if out.returncode != 0 or not streams:
        raise EngineError("file_unreadable", f"Not an image: {path}", 422)
    s = streams[0]
    return s.get("codec_name", ""), int(s.get("width", 0)), int(s.get("height", 0)), s.get("pix_fmt", "")


def banner_info(path: Path) -> BannerInfo:
    codec, w, h, pix = _probe_image(str(path), path.stat().st_mtime_ns)
    has_alpha = codec == "png" and pix.startswith(ALPHA_FORMATS)
    return BannerInfo(asset=path.name, width=w, height=h, has_alpha=has_alpha, warning=None if has_alpha else "no_alpha")


WATERMARK_PREFIX = "watermark-"


def import_banner(project_dir: Path, src: Path, prefix: str = "banner-") -> BannerInfo:
    if not src.is_file():
        raise EngineError("file_not_found", f"File not found: {src}", 404, params={"path": str(src)})
    if src.suffix.lower() != ".png":
        raise EngineError("unsupported_format", "The banner must be a PNG", 400, params={"ext": src.suffix.lower()})
    folder = project_dir / "assets"
    folder.mkdir(parents=True, exist_ok=True)
    dst = folder / f"{prefix}{int(time.time() * 1000)}.png"
    shutil.copy2(src, dst)
    info = banner_info(dst)  # validates it really is an image
    return info
