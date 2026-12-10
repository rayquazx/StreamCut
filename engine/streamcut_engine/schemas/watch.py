"""Phase 5: favourite channels checked for new VODs (the channel watcher)."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

from .source import BatchItem, Platform


class WatchedChannel(BaseModel):
    id: str
    url: str = Field(description="The channel link as the user gave it")
    platform: Platform
    channel: str = Field(description="Channel name / handle as recognized from the link")
    enabled: bool = True
    added_at: float = Field(description="Epoch seconds; VODs published before it are not imported by themselves")
    seeded: bool = Field(default=False, description="The VODs present when it was added are known (marked seen)")
    last_checked: float | None = None
    last_error: str | None = Field(default=None, description="Error code of the last check, if it failed")
    last_queued: int = Field(default=0, description="VODs queued by the last check")
    total_queued: int = 0
    min_duration_min: int = Field(default=10, ge=0, le=600, description="Shorter VODs are ignored")
    auto_analyze: bool = True
    fast_mode: bool | None = Field(default=None, description="null = automatic (on for VODs longer than 30 min)")
    template_id: str | None = Field(default=None, description="Look applied to its new projects after the analysis")
    seen: list[str] = Field(default_factory=list, description="VOD ids already handled (queued, skipped or refused)")


class WatchedChannelCreate(BaseModel):
    url: str = Field(min_length=1, max_length=2048)
    min_duration_min: int = Field(default=10, ge=0, le=600)
    auto_analyze: bool = True
    fast_mode: bool | None = None
    import_latest: int = Field(default=0, ge=0, le=20, description="Also queue this many of its latest VODs now")


class WatchedChannelPatch(BaseModel):
    enabled: bool | None = None
    min_duration_min: int | None = Field(default=None, ge=0, le=600)
    auto_analyze: bool | None = None
    fast_mode: bool | None = None
    clear_fast_mode: bool = Field(default=False, description="Back to automatic fast mode")
    template_id: str | None = None
    clear_template: bool = False


class WatchCheckResult(BaseModel):
    channel_id: str
    error_code: str | None = None
    items: list[BatchItem] = Field(default_factory=list)


class WatchView(BaseModel):
    channels: list[WatchedChannel]
    interval_min: int
    running: bool = Field(description="The periodic check is on (off without network: STREAMCUT_OFFLINE)")
    next_check_at: float | None = None


class WsWatch(BaseModel):
    """Server -> client: the watcher queued new VODs of a channel."""

    type: Literal["watch"] = "watch"
    channel_id: str
    channel: str
    platform: Platform
    queued: list[BatchItem]
