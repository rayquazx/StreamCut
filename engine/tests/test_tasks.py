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


def _gated():
    """A job that runs until its gate opens; records start order."""
    started: list[str] = []
    gates: dict[str, asyncio.Event] = {}

    def make(name: str):
        gates[name] = asyncio.Event()

        async def job(progress) -> None:
            started.append(name)
            await gates[name].wait()

        return job

    return started, gates, make


async def _settle() -> None:
    for _ in range(5):
        await asyncio.sleep(0)


def test_heavy_lane_runs_one_at_a_time_in_order():
    async def main():
        m = TaskManager(lambda lane: {"heavy": 1}.get(lane))
        started, gates, make = _gated()
        a = m.submit("analysis", make("a"))
        b = m.submit("analysis", make("b"))
        c = m.submit("analysis", make("c"))
        await _settle()
        assert started == ["a"]
        assert m.get(a.id).status == TaskStatus.running
        assert (m.get(b.id).status, m.get(b.id).queue_position) == (TaskStatus.queued, 1)
        assert m.get(c.id).queue_position == 2
        gates["a"].set()
        await m.wait(a.id)
        await _settle()
        assert started == ["a", "b"] and m.get(c.id).queue_position == 1
        gates["b"].set(), gates["c"].set()
        await m.wait(b.id)
        await m.wait(c.id)
        return started

    assert asyncio.run(main()) == ["a", "b", "c"]


def test_cancel_queued_and_promote():
    async def main():
        m = TaskManager(lambda lane: 1)
        started, gates, make = _gated()
        a = m.submit("analysis", make("a"))
        b = m.submit("analysis", make("b"))
        c = m.submit("analysis", make("c"))
        d = m.submit("analysis", make("d"))
        await _settle()
        assert m.promote(d.id) and m.get(d.id).queue_position == 2  # d moved above c
        assert not m.promote(a.id)  # running: cannot be moved
        m.cancel(b.id)
        await m.wait(b.id)
        assert m.get(b.id).status == TaskStatus.cancelled and m.get(b.id).queue_position is None
        assert m.get(d.id).queue_position == 1
        for g in gates.values():
            g.set()
        for t in (a, c, d):
            await m.wait(t.id)
        return started

    assert asyncio.run(main()) == ["a", "d", "c"]  # b never started


def test_raising_the_limit_starts_queued_tasks_and_light_kinds_never_wait():
    async def main():
        limit = {"network": 1}
        m = TaskManager(lambda lane: limit.get(lane))
        started, gates, make = _gated()
        m.submit("download", make("d1"))
        m.submit("download", make("d2"))
        m.submit("proxy", make("p"))  # no lane
        await _settle()
        assert sorted(started) == ["d1", "p"]
        limit["network"] = 2
        m.redispatch()
        await _settle()
        assert sorted(started) == ["d1", "d2", "p"]
        for g in gates.values():
            g.set()
        await m.shutdown()

    asyncio.run(main())
