"""Background task models."""

from __future__ import annotations

from enum import Enum

from pydantic import BaseModel, Field

from .export import TaskItem


class TaskStatus(str, Enum):
    queued = "queued"
    running = "running"
    done = "done"
    failed = "failed"
    cancelled = "cancelled"


class TaskTransfer(BaseModel):
    """Byte-level progress for downloads."""

    downloaded_bytes: int
    total_bytes: int | None = None
    speed_bps: float | None = None
    eta_s: float | None = None


class TaskInfo(BaseModel):
    id: str
    kind: str
    status: TaskStatus
    progress: float = Field(ge=0.0, le=1.0, description="0..1")
    message: str = ""
    error: str | None = None
    error_code: str | None = Field(default=None, description="Stable code -> i18n errors.<code>")
    stage: str | None = Field(default=None, description="Current step, e.g. download / audio / poster")
    transfer: TaskTransfer | None = None
    eta_s: float | None = Field(default=None, description="Estimated seconds left (long analysis steps)")
    ref: str | None = Field(default=None, description="Related object id (project id)")
    created_at: float = Field(description="Unix timestamp, seconds")
    count: int | None = Field(default=None, description="Units handled in the current stage (chat messages)")
    paused: bool = Field(default=False, description="Processing is paused globally")
    items: list[TaskItem] | None = Field(default=None, description="Per-item progress of batch tasks (export)")
    queue_position: int | None = Field(
        default=None, description="1-based place in its lane while queued (heavy jobs run a few at a time)"
    )
