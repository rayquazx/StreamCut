"""Fan-out of one-off engine events (not tasks) to every WebSocket client, e.g. the channel watcher's
"new VOD queued". Tasks keep their own stream in TaskManager; this is for everything else."""

from __future__ import annotations

import asyncio
import logging

from pydantic import BaseModel

log = logging.getLogger(__name__)

QUEUE_MAX = 64  # a stalled client drops old events instead of growing without bound


class EventBus:
    def __init__(self) -> None:
        self._subscribers: set[asyncio.Queue[BaseModel]] = set()

    def subscribe(self) -> asyncio.Queue[BaseModel]:
        queue: asyncio.Queue[BaseModel] = asyncio.Queue(maxsize=QUEUE_MAX)
        self._subscribers.add(queue)
        return queue

    def unsubscribe(self, queue: asyncio.Queue[BaseModel]) -> None:
        self._subscribers.discard(queue)

    def publish(self, message: BaseModel) -> None:
        """Call from the event loop."""
        for queue in self._subscribers:
            if queue.full():
                try:
                    queue.get_nowait()
                except asyncio.QueueEmpty:  # raced with the consumer: there is room now
                    pass
            queue.put_nowait(message)
