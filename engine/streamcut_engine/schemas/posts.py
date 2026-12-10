"""Phase 5: titles, captions and hashtags for each clip, per platform, in the clip's language."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

PostPlatform = Literal["tiktok", "shorts", "reels", "youtube"]
POST_PLATFORMS: tuple[str, ...] = ("tiktok", "shorts", "reels", "youtube")


class PostDraft(BaseModel):
    """What to paste when publishing a clip on one platform (project.json -> clip_posts[moment][platform])."""

    title: str = Field(default="", description="Video title (Shorts / YouTube); empty where the platform has none")
    caption: str = Field(default="", description="Caption / description, without the hashtags")
    hashtags: list[str] = Field(default_factory=list, description="Without '#'")
    edited: bool = Field(default=False, description="Changed by the user: regeneration keeps it")
    source: Literal["llm", "rules"] = "rules"


class PostLimits(BaseModel):
    has_title: bool
    title_max: int
    caption_max: int
    hashtags_max: int


class ClipPosts(BaseModel):
    moment_id: str
    language: str | None = None
    posts: dict[str, PostDraft] = Field(description="By platform: tiktok, shorts, reels, youtube")
    texts: dict[str, str] = Field(description="Ready to paste, by platform (title, caption, hashtags)")
    limits: dict[str, PostLimits]
    saved: bool = Field(default=False, description="Generated before (else these are fresh rule-based drafts)")
    llm_used: bool = Field(default=False, description="At least one draft came from the language model")
    llm_error: str | None = Field(default=None, description="Why the model was not used in the last generation")


class PostsGenerate(BaseModel):
    platforms: list[PostPlatform] | None = Field(default=None, description="null = all")
    force: bool = Field(default=False, description="Also replace drafts the user edited")
    use_llm: bool = Field(default=True, description="Local model if available (Ollama), else rules")


class PostPut(BaseModel):
    title: str = Field(default="", max_length=300)
    caption: str = Field(default="", max_length=5000)
    hashtags: list[str] = Field(default_factory=list, max_length=30)
