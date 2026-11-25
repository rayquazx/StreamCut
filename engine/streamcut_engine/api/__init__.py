"""HTTP + WebSocket routes."""

from __future__ import annotations

import asyncio
import os
import secrets

from fastapi import APIRouter, Depends, Header, Request, WebSocket, WebSocketDisconnect, status

from .. import __version__
from ..errors import EngineError
from ..schemas import (
    DemoTaskRequest,
    ErrorResponse,
    HealthResponse,
    TaskInfo,
    WsHello,
    WsTaskUpdate,
)
from ..tasks import TaskManager, demo_job


def _tasks(request: Request) -> TaskManager:
    return request.app.state.tasks


def _token_ok(expected: str | None, given: str | None) -> bool:
    if expected is None:
        return True
    return given is not None and secrets.compare_digest(expected, given)


def require_token(
    request: Request, x_engine_token: str | None = Header(default=None)
) -> None:
    if not _token_ok(request.app.state.token, x_engine_token):
        raise EngineError("unauthorized", "Invalid engine token", status.HTTP_401_UNAUTHORIZED)


_errors = {401: {"model": ErrorResponse}, 404: {"model": ErrorResponse}}
router = APIRouter(dependencies=[Depends(require_token)], responses=_errors)


@router.get("/health", response_model=HealthResponse, operation_id="getHealth")
async def health() -> HealthResponse:
    return HealthResponse(version=__version__, pid=os.getpid())


@router.get("/tasks", response_model=list[TaskInfo], operation_id="listTasks")
async def list_tasks(request: Request) -> list[TaskInfo]:
    return _tasks(request).list()


@router.post("/tasks/demo", response_model=TaskInfo, operation_id="startDemoTask")
async def start_demo_task(body: DemoTaskRequest, request: Request) -> TaskInfo:
    return _tasks(request).submit("demo", demo_job(body.duration_s, body.steps))


@router.post("/tasks/{task_id}/cancel", response_model=TaskInfo, operation_id="cancelTask")
async def cancel_task(task_id: str, request: Request) -> TaskInfo:
    manager = _tasks(request)
    info = manager.get(task_id)
    if info is None:
        raise EngineError("task_not_found", f"Task {task_id} not found", 404)
    manager.cancel(task_id)
    return info


ws_router = APIRouter()


@ws_router.websocket("/ws")
async def events(ws: WebSocket) -> None:
    """Server -> client event stream. Messages: WsHello, then WsTaskUpdate."""
    if not _token_ok(ws.app.state.token, ws.query_params.get("token")):
        await ws.close(code=status.WS_1008_POLICY_VIOLATION)
        return
    manager: TaskManager = ws.app.state.tasks
    queue = manager.subscribe()
    receiver: asyncio.Task[None] | None = None
    try:
        await ws.accept()
        hello = WsHello(version=__version__, tasks=manager.list())
        await ws.send_text(hello.model_dump_json())
        receiver = asyncio.create_task(_drain(ws))
        while not receiver.done():
            getter = asyncio.create_task(queue.get())
            done, _ = await asyncio.wait({getter, receiver}, return_when=asyncio.FIRST_COMPLETED)
            if getter in done:
                await ws.send_text(WsTaskUpdate(task=getter.result()).model_dump_json())
            else:
                getter.cancel()
    except (WebSocketDisconnect, RuntimeError):
        pass  # client went away mid-send
    finally:
        manager.unsubscribe(queue)
        if receiver is not None:
            receiver.cancel()


async def _drain(ws: WebSocket) -> None:
    """Consume client frames; returns when the client disconnects."""
    try:
        while True:
            await ws.receive_text()
    except WebSocketDisconnect:
        return
