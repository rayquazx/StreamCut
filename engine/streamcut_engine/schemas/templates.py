"""Phase 5: look templates — layout + subtitle style + overlays + music, saved once, applied to any clip."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field

from .composition import BatchComposition, ClipComposition
from .editor import ClipEdit

TemplatePart = Literal["layout", "subtitles", "overlays", "music"]
TEMPLATE_PARTS: tuple[str, ...] = ("layout", "subtitles", "overlays", "music")


class LookTemplate(BaseModel):
    """<data dir>/templates/templates.json; files (banner, watermark, music) in <data dir>/templates/<id>/."""

    id: str
    name: str
    created_at: float
    parts: list[TemplatePart]
    batch: dict[str, Any] = Field(default_factory=dict, description="BatchComposition fields")
    clip: dict[str, Any] = Field(default_factory=dict, description="ClipComposition fields (geometry, boxes in %)")
    edit: dict[str, Any] = Field(default_factory=dict, description="ClipEdit fields (style, emoji, music levels)")
    assets: dict[str, str] = Field(default_factory=dict, description="Role (banner / watermark / music) -> file name")
    has_thumb: bool = False


class TemplateCreate(BaseModel):
    name: str = Field(min_length=1, max_length=60)
    project_id: str
    moment_id: str = Field(description="The clip whose look is saved")
    parts: list[TemplatePart] = Field(default_factory=lambda: list(TEMPLATE_PARTS), min_length=1)


class TemplateApply(BaseModel):
    scope: Literal["clip", "selected"] = Field(
        description="clip: this clip only (batch-wide things like the frame format stay); "
                    "selected: the project's batch settings and every selected clip"
    )
    moment_id: str | None = Field(default=None, description="Required for scope=clip")


class TemplateUndo(BaseModel):
    """What applying replaced: POST /projects/{id}/templates/restore puts it back."""

    composition: BatchComposition
    clip_compositions: dict[str, ClipComposition | None] = Field(default_factory=dict)
    clip_edits: dict[str, ClipEdit | None] = Field(default_factory=dict)


class TemplateApplied(BaseModel):
    template_id: str
    clips: int = Field(description="Clips changed")
    skipped: list[str] = Field(default_factory=list, description="Batch-wide fields not applied to a single clip")
    undo: TemplateUndo
