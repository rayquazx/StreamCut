"""Background task manager.

Long-running jobs run as asyncio tasks (blocking work is offloaded to threads
via `run_in_thread`). Every state change is pushed to all subscribers
(WebSocket clients). Any task can be cancelled.

Heavy kinds go through lanes (a job queue): at most `limit(lane)` tasks of a lane
run at once, the rest wait as `queued` with a `queue_position` (several VODs can be
added; Whisper runs one at a time). Limits are read on the fly; queued tasks can be
moved up. Other kinds (previews, proxies, model downloads) start immediately.
"""

from __future__ import annotations

import asyncio
import contextlib
import contextvars
import logging
import threading
import time
import uuid
from collections.abc import Awaitable, Callable
from typing import Protocol, TypeVar

from ..errors import EngineError
from ..logging_setup import log_job
from ..resources import governor, task_id, task_label
from ..schemas import TaskInfo, TaskStatus, TaskTransfer
from ..schemas.export import TaskItem

log = logging.getLogger(__name__)

T = TypeVar("T")


class ProgressFn(Protocol):
    def __call__(
        self,
        value: float,
        message: str = "",
        *,
        stage: str | None = None,
        transfer: TaskTransfer | None = None,
        eta_s: float | None = None,
        items: list[TaskItem] | None = None,
        count: int | None = None,
    ) -> None: ...


JobFn = Callable[[ProgressFn], Awaitable[None]]

_FINISHED = {TaskStatus.done, TaskStatus.failed, TaskStatus.cancelled}
KEEP_FINISHED_S = 3600  # finished tasks stay visible for an hour...
KEEP_FINISHED_MAX = 200  # ...but never more than this many (long sessions must not grow forever)
SUBSCRIBER_QUEUE_MAX = 256  # a stalled WebSocket client gets coalesced updates, not unbounded memory

# task kind -> lane; kinds not listed run without a limit
LANES: dict[str, str] = {
    "download": "network", "import": "network", "analysis": "heavy", "export": "export",
    # fast mode: the preview and "download the full video" share the downloads limit; the clips' pieces
    # ("sections") are small and someone is waiting for them, so they start at once
    "preview_video": "network", "full_video": "network",
    "compilation": "export",  # one heavy render at a time, after / before the exports
}
DEFAULT_LIMITS: dict[str, int] = {"network": 2, "heavy": 1, "export": 1}
LimitFn = Callable[[str], "int | None"]


class TaskManager:
    def __init__(self, limits: LimitFn | None = None) -> None:
        self._tasks: dict[str, TaskInfo] = {}
        self._handles: dict[str, asyncio.Task[None]] = {}
        self._subscribers: set[asyncio.Queue[TaskInfo]] = set()
        self._finished_at: dict[str, float] = {}
        self._limits: LimitFn = limits or DEFAULT_LIMITS.get
        self._waiting: dict[str, list[str]] = {}  # lane -> queued task ids, in run order
        self._running: dict[str, set[str]] = {}  # lane -> task ids holding a slot
        self._wakeups: dict[str, asyncio.Event] = {}
        self._finish_listeners: list[Callable[[TaskInfo], None]] = []
        governor.on_pause_change(self._on_pause)

    # --- subscriptions ---------------------------------------------------
    def subscribe(self) -> asyncio.Queue[TaskInfo]:
        queue: asyncio.Queue[TaskInfo] = asyncio.Queue(maxsize=SUBSCRIBER_QUEUE_MAX)
        self._subscribers.add(queue)
        return queue

    def unsubscribe(self, queue: asyncio.Queue[TaskInfo]) -> None:
        self._subscribers.discard(queue)

    def _publish(self, info: TaskInfo) -> None:
        snapshot = info.model_copy(deep=True)
        for queue in self._subscribers:
            if queue.full():
                _coalesce(queue)
            queue.put_nowait(snapshot)

    def _on_pause(self, paused: bool) -> None:
        for info in self._tasks.values():
            if info.status in (TaskStatus.queued, TaskStatus.running) and info.paused != paused:
                info.paused = paused
                self._publish(info)

    # --- queries ---------------------------------------------------------
    def list(self) -> list[TaskInfo]:
        return [t.model_copy(deep=True) for t in self._tasks.values()]

    def get(self, task_id: str) -> TaskInfo | None:
        info = self._tasks.get(task_id)
        return info.model_copy(deep=True) if info else None

    def find_active(self, ref: str) -> TaskInfo | None:
        for info in self._tasks.values():
            if info.ref == ref and info.status not in _FINISHED:
                return info.model_copy(deep=True)
        return None

    # --- lifecycle -------------------------------------------------------
    def _prune(self, now: float) -> None:
        """Forget finished tasks older than KEEP_FINISHED_S, and the oldest ones beyond KEEP_FINISHED_MAX."""
        by_age = sorted(self._finished_at.items(), key=lambda kv: kv[1])
        excess = len(by_age) - KEEP_FINISHED_MAX
        for i, (task_id, finished) in enumerate(by_age):
            if i < excess or now - finished > KEEP_FINISHED_S:
                self._tasks.pop(task_id, None)
                self._finished_at.pop(task_id, None)

    def submit(self, kind: str, job: JobFn, ref: str | None = None) -> TaskInfo:
        self._prune(time.time())
        task_id = uuid.uuid4().hex[:12]
        info = TaskInfo(
            id=task_id,
            kind=kind,
            status=TaskStatus.queued,
            progress=0.0,
            ref=ref,
            created_at=time.time(),
            paused=governor.paused,
        )
        self._tasks[task_id] = info
        self._publish(info)
        self._handles[task_id] = asyncio.create_task(self._run(info, job))
        log.info("task %s (%s) submitted ref=%s", task_id, kind, ref)
        return info.model_copy(deep=True)

    def cancel(self, task_id: str) -> bool:
        handle = self._handles.get(task_id)
        if handle is None or handle.done():
            return False
        handle.cancel()
        return True

    def on_finished(self, fn: Callable[[TaskInfo], None]) -> None:
        """Called (in the event loop) once a task has fully ended: chain the next job from here."""
        self._finish_listeners.append(fn)

    def promote(self, task_id: str) -> bool:
        """Move a queued task one place up in its lane."""
        info = self._tasks.get(task_id)
        lane = LANES.get(info.kind) if info else None
        waiting = self._waiting.get(lane or "", [])
        if task_id not in waiting:
            return False
        i = waiting.index(task_id)
        if i > 0:
            waiting[i - 1], waiting[i] = waiting[i], waiting[i - 1]
            self._publish_positions(lane)  # type: ignore[arg-type]
        return True

    def redispatch(self) -> None:
        """Start queued tasks after a limit was raised (Settings)."""
        for lane in list(self._waiting):
            self._dispatch(lane)

    # --- lanes -----------------------------------------------------------
    def _limit(self, lane: str) -> int:
        value = self._limits(lane)
        return max(1, int(value)) if value is not None else 1 << 30

    def _dispatch(self, lane: str) -> None:
        waiting, running = self._waiting.setdefault(lane, []), self._running.setdefault(lane, set())
        while waiting and len(running) < self._limit(lane):
            task_id = waiting.pop(0)
            running.add(task_id)
            self._tasks[task_id].queue_position = None
            self._wakeups.pop(task_id).set()
        self._publish_positions(lane)

    def _publish_positions(self, lane: str) -> None:
        for pos, task_id in enumerate(self._waiting.get(lane, []), start=1):
            info = self._tasks[task_id]
            if info.queue_position != pos:
                info.queue_position = pos
                self._publish(info)

    async def _acquire(self, info: TaskInfo, lane: str) -> None:
        event = asyncio.Event()
        self._wakeups[info.id] = event
        self._waiting.setdefault(lane, []).append(info.id)
        self._dispatch(lane)
        if not event.is_set():
            log.info("task %s (%s) queued at %s in lane %s", info.id, info.kind, info.queue_position, lane)
        await event.wait()

    def _release(self, task_id: str, lane: str) -> None:
        waiting = self._waiting.get(lane, [])
        if task_id in waiting:
            waiting.remove(task_id)
        self._running.get(lane, set()).discard(task_id)
        self._wakeups.pop(task_id, None)
        self._tasks[task_id].queue_position = None
        self._dispatch(lane)

    async def wait(self, task_id: str) -> None:
        handle = self._handles.get(task_id)
        if handle is not None:
            await asyncio.gather(handle, return_exceptions=True)

    async def shutdown(self) -> None:
        handles = [h for h in self._handles.values() if not h.done()]
        for handle in handles:
            handle.cancel()
        await asyncio.gather(*handles, return_exceptions=True)

    async def _run(self, info: TaskInfo, job: JobFn) -> None:
        def progress(
            value: float,
            message: str = "",
            *,
            stage: str | None = None,
            transfer: TaskTransfer | None = None,
            eta_s: float | None = None,
            items: list[TaskItem] | None = None,
            count: int | None = None,
        ) -> None:
            info.progress = min(max(value, 0.0), 1.0)
            info.count = count
            if items is not None:
                info.items = items
            info.message = message
            if stage is not None:
                info.stage = stage
            info.transfer = transfer
            info.eta_s = round(eta_s, 1) if eta_s is not None else None
            self._publish(info)

        task_label.set(info.kind)  # ffmpeg / threads started by this job report what they do
        task_id.set(info.id)
        log_job.set(f"{info.kind}:{info.id}")  # every log line of this job carries its id
        lane = LANES.get(info.kind)
        try:
            if lane is not None:
                await self._acquire(info, lane)  # waits for a free slot (cancel works while queued)
            info.status = TaskStatus.running
            self._publish(info)
            await job(progress)
        except asyncio.CancelledError:
            info.status = TaskStatus.cancelled
            log.info("task %s cancelled", info.id)
        except EngineError as exc:
            info.status = TaskStatus.failed
            info.error = exc.message
            info.error_code = exc.code
            log.warning("task %s failed: %s (%s)", info.id, exc.code, exc.message)
        except Exception as exc:  # noqa: BLE001 - report any job failure to UI
            info.status = TaskStatus.failed
            info.error = str(exc) or exc.__class__.__name__
            info.error_code = "internal"
            log.exception("task %s failed", info.id)
        else:
            info.status = TaskStatus.done
            info.progress = 1.0
            log.info("task %s done", info.id)
        finally:
            if lane is not None:
                self._release(info.id, lane)
            self._handles.pop(info.id, None)
            info.transfer = None
            info.eta_s = None
            info.paused = False
            assert info.status in _FINISHED
            self._finished_at[info.id] = time.time()
            self._publish(info)
            snapshot = info.model_copy(deep=True)
            for fn in self._finish_listeners:
                try:
                    fn(snapshot)
                except Exception:  # noqa: BLE001 - a listener must not break the task manager
                    log.exception("task %s: finish listener failed", info.id)


def _coalesce(queue: asyncio.Queue[TaskInfo]) -> None:
    """Keep only the newest snapshot of each task (a later state supersedes an earlier one)."""
    latest: dict[str, TaskInfo] = {}
    while not queue.empty():
        info = queue.get_nowait()
        latest.pop(info.id, None)  # re-insert so the order follows the latest update
        latest[info.id] = info
    for info in list(latest.values())[-(SUBSCRIBER_QUEUE_MAX - 1):]:
        queue.put_nowait(info)


async def run_in_thread(fn: Callable[[threading.Event], T]) -> T:
    """Run blocking `fn(cancel_event)` in a worker thread.

    If the awaiting task is cancelled, the event is set and we wait for the
    thread to wind down (so files/processes are closed) before re-raising.
    """
    cancel = threading.Event()
    loop = asyncio.get_running_loop()
    ctx = contextvars.copy_context()  # keeps the task label in the worker thread
    future = loop.run_in_executor(None, ctx.run, fn, cancel)
    try:
        return await asyncio.shield(future)
    except asyncio.CancelledError:
        cancel.set()
        with contextlib.suppress(BaseException):
            await future
        raise


class ThreadProgress:
    """Thread-safe, throttled bridge from a worker thread to a ProgressFn."""

    def __init__(self, progress: ProgressFn, min_interval_s: float = 0.25) -> None:
        self._progress = progress
        self._loop = asyncio.get_running_loop()
        self._min_interval = min_interval_s
        self._last = 0.0

    def __call__(
        self,
        value: float,
        message: str = "",
        *,
        stage: str | None = None,
        transfer: TaskTransfer | None = None,
        eta_s: float | None = None,
        count: int | None = None,
        force: bool = False,
    ) -> None:
        now = time.monotonic()
        if not force and now - self._last < self._min_interval:
            return
        self._last = now
        self._loop.call_soon_threadsafe(
            lambda: self._progress(value, message, stage=stage, transfer=transfer, eta_s=eta_s, count=count)
        )


def demo_job(duration_s: float, steps: int) -> JobFn:
    async def run(progress: ProgressFn) -> None:
        delay = duration_s / steps
        for i in range(1, steps + 1):
            await asyncio.sleep(delay)
            progress(i / steps, f"step {i}/{steps}")

    return run
