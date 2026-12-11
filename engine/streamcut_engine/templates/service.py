"""Look templates: a clip's full look saved globally and applied to clips of any project.

A template copies its files (banner, watermark, music) into its own folder, so it keeps working
after the source project is deleted; applying imports them into the target project's assets with
the usual import functions (same checks as an upload). Applying returns an undo snapshot.
"""

from __future__ import annotations

import json
import logging
import os
import re
import shutil
import threading
import time
from pathlib import Path
from typing import Any

from ..analysis.cache import write_json_atomic
from ..composition import assets as comp_assets
from ..composition.service import CompositionService
from ..detect.moments import MomentService
from ..editor.music import import_music
from ..errors import EngineError
from ..models import data_dir
from ..projects import ProjectStore
from ..schemas import BatchComposition, ClipComposition, ClipEdit, ClipMusic, Project
from ..schemas.templates import (
    LookTemplate,
    TemplateApplied,
    TemplateApply,
    TemplateCreate,
    TemplateUndo,
)

log = logging.getLogger(__name__)

INDEX = "templates.json"
MAX_TEMPLATES = 100
THUMB = "thumb.jpg"

# what each part takes from the batch, the clip and the editor
BATCH_FIELDS = {
    "layout": ("format", "layout", "fill", "background_id", "background_color", "bg_blur", "bg_dim"),
    "subtitles": ("subtitles_enabled", "subtitle_style"),
    "overlays": ("banner_enabled", "hook_enabled", "hook_duration", "progress", "watermark_opacity",
                 "safe_platform", "show_safe_zones"),
    "music": (),
}
CLIP_FIELDS = {
    "layout": ("fill", "crop_mode", "manual_x", "manual_y", "zoom", "fit_y", "fit_zoom", "sharpen", "split", "pip"),
    "subtitles": ("subtitles",),
    "overlays": ("banner", "hook", "watermark"),
    "music": (),
}
EDIT_FIELDS = {"layout": (), "subtitles": ("style_id", "style", "emoji_auto"), "overlays": (), "music": ()}
# batch-wide: a single clip cannot have its own (applied with scope=selected only)
BATCH_ONLY = ("format", "background_id", "background_color", "bg_blur", "bg_dim", "subtitles_enabled", "banner_enabled", "hook_enabled", "hook_duration",
              "progress", "watermark", "watermark_opacity", "safe_platform", "show_safe_zones")


def templates_dir() -> Path:
    env = os.environ.get("STREAMCUT_TEMPLATES_DIR")
    return Path(env) if env else data_dir() / "templates"


def _slug(name: str) -> str:
    return re.sub(r"[^\w-]+", "-", name.lower(), flags=re.UNICODE).strip("-")[:32] or "look"


class TemplateService:
    def __init__(self, store: ProjectStore, moments: MomentService, composition: CompositionService,
                 root: Path | None = None) -> None:
        self.store = store
        self.moments = moments
        self.composition = composition
        self._root = root
        self._lock = threading.Lock()

    # --- storage -----------------------------------------------------------------------
    @property
    def root(self) -> Path:
        return self._root or templates_dir()

    def list(self) -> list[LookTemplate]:
        path = self.root / INDEX
        if not path.is_file():
            return []
        try:
            items = json.loads(path.read_text(encoding="utf-8")).get("templates", [])
            return [LookTemplate.model_validate(x) for x in items]
        except (OSError, ValueError) as exc:
            log.warning("templates index unreadable: %s", exc)
            return []

    def _save(self, items: list[LookTemplate]) -> None:
        self.root.mkdir(parents=True, exist_ok=True)
        write_json_atomic(self.root / INDEX, {"templates": [t.model_dump(mode="json") for t in items]})

    def get(self, template_id: str) -> LookTemplate:
        t = next((x for x in self.list() if x.id == template_id), None)
        if t is None:
            raise EngineError("template_not_found", f"Template {template_id} not found", 404)
        return t

    def folder(self, template_id: str) -> Path:
        return self.root / template_id

    def thumb_path(self, template_id: str) -> Path:
        return self.folder(template_id) / THUMB

    # --- save ----------------------------------------------------------------------------
    def create(self, req: TemplateCreate) -> LookTemplate:
        p = self.store.load(req.project_id)
        self._moment(req.project_id, req.moment_id)
        clip = self.composition.effective_clip(p.clip_compositions.get(req.moment_id, ClipComposition()), p.composition)
        edit = p.clip_edits.get(req.moment_id, ClipEdit())
        parts = list(dict.fromkeys(req.parts))
        batch: dict[str, Any] = {}
        clip_out: dict[str, Any] = {}
        edit_out: dict[str, Any] = {}
        for part in parts:
            batch.update(p.composition.model_dump(mode="json", include=set(BATCH_FIELDS[part])))
            clip_out.update(clip.model_dump(mode="json", include=set(CLIP_FIELDS[part])))
            edit_out.update(edit.model_dump(mode="json", include=set(EDIT_FIELDS[part])))
        if "layout" in parts:  # the layout the clip really shows (its own, else the batch one)
            batch["layout"] = ClipComposition(layout=clip.layout or p.composition.layout).model_dump(mode="json")["layout"]
        if "subtitles" in parts and not edit_out.get("style_id"):
            edit_out["style_id"] = p.composition.subtitle_style  # the clip shows the batch style
        files: dict[str, Path] = {}
        if "overlays" in parts:
            banner = self.composition.banner_name(p, clip)
            if banner:
                files["banner"] = Path(p.dir) / "assets" / banner
            if p.composition.watermark_asset:
                files["watermark"] = Path(p.dir) / "assets" / p.composition.watermark_asset
        if "music" in parts and edit.music:
            files["music"] = Path(p.dir) / "assets" / edit.music.asset
            edit_out["music"] = edit.music.model_dump(mode="json", exclude={"asset"})

        with self._lock:
            items = self.list()
            if len(items) >= MAX_TEMPLATES:
                raise EngineError("too_many_templates", "Too many templates", 409, params={"max": MAX_TEMPLATES})
            tid = f"{_slug(req.name)}-{int(time.time() * 1000)}"
            folder = self.folder(tid)
            folder.mkdir(parents=True, exist_ok=True)
            names: dict[str, str] = {}
            for role, src in files.items():
                if not src.is_file():
                    log.warning("template %s: %s file %s is missing, skipped", tid, role, src)
                    continue
                dst = folder / f"{role}{src.suffix.lower()}"
                shutil.copy2(src, dst)
                names[role] = dst.name
            t = LookTemplate(id=tid, name=req.name.strip(), created_at=time.time(), parts=parts, batch=batch,
                             clip=clip_out, edit=edit_out, assets=names)
            self._save([*items, t])
        log.info("template %s saved from %s/%s (%s)", tid, req.project_id, req.moment_id, ", ".join(parts))
        return t

    def set_thumb(self, template_id: str, frame: Path) -> LookTemplate:
        with self._lock:
            items = self.list()
            t = next((x for x in items if x.id == template_id), None)
            if t is None:
                raise EngineError("template_not_found", f"Template {template_id} not found", 404)
            shutil.copy2(frame, self.thumb_path(template_id))
            t.has_thumb = True
            self._save(items)
            return t

    def delete(self, template_id: str) -> list[LookTemplate]:
        with self._lock:
            items = self.list()
            if not any(t.id == template_id for t in items):
                raise EngineError("template_not_found", f"Template {template_id} not found", 404)
            self._save([t for t in items if t.id != template_id])
        shutil.rmtree(self.folder(template_id), ignore_errors=True)
        return self.list()

    # --- apply -----------------------------------------------------------------------------
    def _moment(self, project_id: str, moment_id: str) -> Any:
        m = next((x for x in self.moments.list(project_id).moments if x.id == moment_id), None)
        if m is None:
            raise EngineError("moment_not_found", f"Moment {moment_id} not found", 404)
        return m

    def _import(self, t: LookTemplate, role: str, p: Project) -> str | None:
        """The template's file copied into the project (validated like an upload); None when missing."""
        name = t.assets.get(role)
        src = self.folder(t.id) / name if name else None
        if src is None or not src.is_file():
            return None
        project_dir = Path(p.dir)
        if role == "music":
            return import_music(project_dir, src).asset
        prefix = "watermark-" if role == "watermark" else "banner-"
        return comp_assets.import_banner(project_dir, src, prefix=prefix).asset

    def apply(self, project_id: str, template_id: str, req: TemplateApply) -> TemplateApplied:
        t = self.get(template_id)
        if req.scope == "clip":
            if not req.moment_id:
                raise EngineError("invalid_request", "moment_id is required for one clip", 400)
            self._moment(project_id, req.moment_id)
            clips = [req.moment_id]
        else:
            clips = [m.id for m in self.moments.list(project_id).moments if m.selected]
        p = self.store.load(project_id)
        banner = self._import(t, "banner", p) if "overlays" in t.parts else None
        watermark = self._import(t, "watermark", p) if "overlays" in t.parts and req.scope == "selected" else None
        music = self._import(t, "music", p) if "music" in t.parts else None

        with self.composition._lock:
            p = self.store.load(project_id)
            undo = TemplateUndo(composition=p.composition.model_copy(deep=True),
                                clip_compositions={m: p.clip_compositions.get(m) for m in clips},
                                clip_edits={m: p.clip_edits.get(m) for m in clips})
            skipped: list[str] = []
            if req.scope == "selected":
                update = dict(t.batch)
                if "overlays" in t.parts:
                    update["banner_asset"] = banner
                    update["watermark_asset"] = watermark
                p.composition = BatchComposition.model_validate(p.composition.model_dump(mode="json") | update)
            else:
                skipped = [k for k in BATCH_ONLY if k in t.batch or (k == "watermark" and "watermark" in t.assets)]
            for mid in clips:
                clip = p.clip_compositions.get(mid, ClipComposition())
                cu = dict(t.clip)
                if "layout" in t.parts:
                    cu["layout"] = t.batch.get("layout") if req.scope == "clip" else None  # batch layout is set
                if "overlays" in t.parts:
                    # the template's banner: shared by the batch, or this clip's own
                    cu["banner_asset"] = banner if req.scope == "clip" else None
                    cu["banner_off"] = banner is None and req.scope == "clip" and "banner" not in t.assets
                p.clip_compositions[mid] = ClipComposition.model_validate(clip.model_dump(mode="json") | cu)
                edit = p.clip_edits.get(mid, ClipEdit())
                eu = {k: v for k, v in t.edit.items() if k != "music"}
                if "music" in t.parts:
                    eu["music"] = ClipMusic(asset=music, **t.edit.get("music", {})).model_dump(mode="json") if music else None
                p.clip_edits[mid] = ClipEdit.model_validate(edit.model_dump(mode="json") | eu)
            self.store.save(p)
        log.info("template %s applied to %s (%s, %d clip(s))", t.id, project_id, req.scope, len(clips))
        return TemplateApplied(template_id=t.id, clips=len(clips), skipped=skipped, undo=undo)

    def restore(self, project_id: str, undo: TemplateUndo) -> None:
        with self.composition._lock:
            p = self.store.load(project_id)
            p.composition = undo.composition
            for mid, c in undo.clip_compositions.items():
                if c is None:
                    p.clip_compositions.pop(mid, None)
                else:
                    p.clip_compositions[mid] = c
            for mid, e in undo.clip_edits.items():
                if e is None:
                    p.clip_edits.pop(mid, None)
                else:
                    p.clip_edits[mid] = e
            self.store.save(p)
