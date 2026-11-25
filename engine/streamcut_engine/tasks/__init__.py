"""Background task manager.

Long-running jobs run as asyncio tasks (CPU-heavy work will be offloaded to
threads/processes inside the job). Every state change is pushed to all
subscribers (WebSocket clients). Any task can be cancelled.
"""

from __future__ import annotations

import asyncio
import logging
import time
import uuid
from collections.abc import Awaitable, Callable

from ..schemas import TaskInfo, TaskStatus

log = logging.getLogger(__name__)

ProgressFn = Callable[[float, str], None]
JobFn = Callable[[ProgressFn], Awaitable[None]]

_FINISHED = {TaskStatus.done, TaskStatus.failed, TaskStatus.cancelled}


class TaskManager:
    def __init__(self) -> None:
        self._tasks: dict[str, TaskInfo] = {}
        self._handles: dict[str, asyncio.Task[None]] = {}
        self._subscribers: set[asyncio.Queue[TaskInfo]] = set()

    # --- subscriptions ---------------------------------------------------
    def subscribe(self) -> asyncio.Queue[TaskInfo]:
        queue: asyncio.Queue[TaskInfo] = asyncio.Queue()
        self._subscribers.add(queue)
        return queue

    def unsubscribe(self, queue: asyncio.Queue[TaskInfo]) -> None:
        self._subscribers.discard(queue)

    def _publish(self, info: TaskInfo) -> None:
        snapshot = info.model_copy()
        for queue in self._subscribers:
            queue.put_nowait(snapshot)

    # --- queries ---------------------------------------------------------
    def list(self) -> list[TaskInfo]:
        return [t.model_copy() for t in self._tasks.values()]

    def get(self, task_id: str) -> TaskInfo | None:
        info = self._tasks.get(task_id)
        return info.model_copy() if info else None

    # --- lifecycle -------------------------------------------------------
    def submit(self, kind: str, job: JobFn) -> TaskInfo:
        task_id = uuid.uuid4().hex[:12]
        info = TaskInfo(
            id=task_id,
            kind=kind,
            status=TaskStatus.queued,
            progress=0.0,
            created_at=time.time(),
        )
        self._tasks[task_id] = info
        self._publish(info)
        self._handles[task_id] = asyncio.create_task(self._run(info, job))
        log.info("task %s (%s) submitted", task_id, kind)
        return info.model_copy()

    def cancel(self, task_id: str) -> bool:
        handle = self._handles.get(task_id)
        if handle is None or handle.done():
            return False
        handle.cancel()
        return True

    async def shutdown(self) -> None:
        handles = [h for h in self._handles.values() if not h.done()]
        for handle in handles:
            handle.cancel()
        await asyncio.gather(*handles, return_exceptions=True)

    async def _run(self, info: TaskInfo, job: JobFn) -> None:
        def progress(value: float, message: str = "") -> None:
            info.progress = min(max(value, 0.0), 1.0)
            info.message = message
            self._publish(info)

        info.status = TaskStatus.running
        self._publish(info)
        try:
            await job(progress)
        except asyncio.CancelledError:
            info.status = TaskStatus.cancelled
            log.info("task %s cancelled", info.id)
        except Exception as exc:  # noqa: BLE001 - report any job failure to UI
            info.status = TaskStatus.failed
            info.error = str(exc) or exc.__class__.__name__
            log.exception("task %s failed", info.id)
        else:
            info.status = TaskStatus.done
            info.progress = 1.0
            log.info("task %s done", info.id)
        finally:
            self._handles.pop(info.id, None)
            assert info.status in _FINISHED
            self._publish(info)


def demo_job(duration_s: float, steps: int) -> JobFn:
    async def run(progress: ProgressFn) -> None:
        delay = duration_s / steps
        for i in range(1, steps + 1):
            await asyncio.sleep(delay)
            progress(i / steps, f"step {i}/{steps}")

    return run
