import asyncio
import time

from streamcut_engine import tasks as tasks_mod
from streamcut_engine.schemas import TaskStatus
from streamcut_engine.tasks import TaskManager


async def _noop(progress) -> None:
    progress(0.5)


def test_finished_tasks_are_pruned(monkeypatch):
    monkeypatch.setattr(tasks_mod, "KEEP_FINISHED_MAX", 3)

    async def main() -> TaskManager:
        m = TaskManager()
        for _ in range(5):
            info = m.submit("demo", _noop)
            await m.wait(info.id)
        return m

    m = asyncio.run(main())
    m._prune(time.time())  # submit() prunes before each new task; do it once more after the last one
    assert len(m.list()) == 3
    assert all(t.status == TaskStatus.done for t in m.list())


def test_old_finished_tasks_expire(monkeypatch):
    async def main() -> TaskManager:
        m = TaskManager()
        info = m.submit("demo", _noop)
        await m.wait(info.id)
        return m

    m = asyncio.run(main())
    t = next(iter(m._finished_at.values()))
    m._prune(t + tasks_mod.KEEP_FINISHED_S - 1)
    assert len(m.list()) == 1
    m._prune(t + tasks_mod.KEEP_FINISHED_S + 1)
    assert m.list() == []


def test_running_tasks_are_never_pruned(monkeypatch):
    monkeypatch.setattr(tasks_mod, "KEEP_FINISHED_MAX", 0)

    async def main() -> int:
        m = TaskManager()
        gate = asyncio.Event()

        async def blocked(progress) -> None:
            await gate.wait()

        info = m.submit("demo", blocked)
        await asyncio.sleep(0)
        m._prune(1e12)
        alive = len(m.list())
        gate.set()
        await m.wait(info.id)
        return alive

    assert asyncio.run(main()) == 1


def test_stalled_subscriber_keeps_latest_state_per_task(monkeypatch):
    monkeypatch.setattr(tasks_mod, "SUBSCRIBER_QUEUE_MAX", 4)

    async def main():
        m = TaskManager()
        q = m.subscribe()  # never read: a stalled WebSocket client

        async def chatty(progress) -> None:
            for i in range(50):
                progress(i / 50)
                await asyncio.sleep(0)

        a = m.submit("demo", chatty)
        b = m.submit("demo", _noop)
        await m.wait(a.id)
        await m.wait(b.id)
        out = []
        while not q.empty():
            out.append(q.get_nowait())
        return a.id, b.id, out

    a, b, out = asyncio.run(main())
    assert len(out) <= 4
    final = {t.id: t.status for t in out}
    assert final[a] == TaskStatus.done and final[b] == TaskStatus.done  # final states are never dropped
