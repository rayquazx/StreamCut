"""API contract models. Every change here must be followed by `npm run contract`
(regenerates shared/openapi.json and shared/src/api.gen.ts)."""

from enum import Enum
from typing import Annotated, Literal, Union

from pydantic import BaseModel, Field


class HealthResponse(BaseModel):
    status: Literal["ok"] = "ok"
    version: str
    pid: int


class TaskStatus(str, Enum):
    queued = "queued"
    running = "running"
    done = "done"
    failed = "failed"
    cancelled = "cancelled"


class TaskInfo(BaseModel):
    id: str
    kind: str
    status: TaskStatus
    progress: float = Field(ge=0.0, le=1.0, description="0..1")
    message: str = ""
    error: str | None = None
    created_at: float = Field(description="Unix timestamp, seconds")


class DemoTaskRequest(BaseModel):
    """Synthetic task used to verify the progress/cancel pipeline end to end."""

    duration_s: float = Field(default=5.0, gt=0, le=600)
    steps: int = Field(default=20, ge=1, le=1000)


class ErrorResponse(BaseModel):
    code: str
    message: str


# --- WebSocket server -> client messages -----------------------------------


class WsHello(BaseModel):
    type: Literal["hello"] = "hello"
    version: str
    tasks: list[TaskInfo]


class WsTaskUpdate(BaseModel):
    type: Literal["task"] = "task"
    task: TaskInfo


WsServerMessage = Annotated[Union[WsHello, WsTaskUpdate], Field(discriminator="type")]

# Models that are not used by any REST route but belong to the contract.
WS_MODELS: list[type[BaseModel]] = [WsHello, WsTaskUpdate]
