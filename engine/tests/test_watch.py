"""Channel watcher: fake listing and batch, fake clock (no network)."""

import asyncio

import pytest

from streamcut_engine.errors import EngineError
from streamcut_engine.events import EventBus
from streamcut_engine.schemas import (
    AppSettings,
    BatchItem,
    BatchResponse,
    ChannelVod,
    ChannelVods,
    Platform,
    WatchedChannelCreate,
    WatchedChannelPatch,
)
from streamcut_engine.watch.service import LIVE_GRACE_S, Watcher

URL = "https://www.twitch.tv/streamer"
NOW = 2_000_000_000.0


def vod(n: int, published: float, duration: float | None = 3600.0, project_id=None) -> ChannelVod:
    return ChannelVod(url=f"https://www.twitch.tv/videos/{n}", video_id=str(n), title=f"VOD {n}",
                      duration_s=duration, published_at=published, project_id=project_id)


class FakeBatch:
    def __init__(self):
        self.vods: list[ChannelVod] = []
        self.fail: dict[str, str] = {}
        self.listing_error: str | None = None
        self.enqueued: list = []

    async def channel_vods(self, url, limit):
        if self.listing_error:
            raise EngineError(self.listing_error, "boom", 503)
        return ChannelVods(platform=Platform.twitch, channel="streamer", url=url, vods=self.vods[:limit])

    async def enqueue(self, req):
        self.enqueued.append(req)
        items = []
        for u in req.urls:
            if u in self.fail:
                items.append(BatchItem(url=u, status="failed", error_code=self.fail[u]))
            else:
                items.append(BatchItem(url=u, status="queued", project_id=f"p{u[-1]}"))
        return BatchResponse(items=items)


class Clock:
    def __init__(self, t=NOW):
        self.t = t

    def __call__(self):
        return self.t


@pytest.fixture
def env(tmp_path):
    batch, clock, bus = FakeBatch(), Clock(), EventBus()
    settings = AppSettings(watch_interval_min=60)
    w = Watcher(batch, lambda: settings, bus, path=tmp_path / "channels.json", clock=clock)  # type: ignore[arg-type]
    return w, batch, clock, bus


def run(coro):
    return asyncio.run(coro)


def test_adding_marks_backlog_seen_and_imports_only_latest(env):
    w, batch, clock, _ = env
    batch.vods = [vod(3, NOW - 86400), vod(2, NOW - 2 * 86400), vod(1, NOW - 3 * 86400)]
    res = run(w.add(WatchedChannelCreate(url=URL, import_latest=1)))
    assert [i.url for i in res.items] == ["https://www.twitch.tv/videos/3"]
    ch = w.view().channels[0]
    assert ch.id == "twitch-streamer" and ch.seeded
    assert set(ch.seen) == {"1", "2", "3"}
    # nothing new on the next check
    clock.t += 3600
    assert run(w.check(ch.id)).items == []
    assert len(batch.enqueued) == 1


def test_new_vods_queued_oldest_first_with_filters_and_event(env):
    w, batch, clock, bus = env
    batch.vods = [vod(1, NOW - 86400)]
    run(w.add(WatchedChannelCreate(url=URL, min_duration_min=30)))
    q = bus.subscribe()

    async def check_and_events():
        res = await w.check("twitch-streamer")
        return res, [q.get_nowait() for _ in range(q.qsize())]

    clock.t += 3 * 3600
    batch.vods = [
        vod(5, clock.t - 3000, 3000),            # ended right now: still live? left for later
        vod(4, clock.t - 7200, 600),             # too short
        vod(3, clock.t - 9000, 3600),
        vod(2, clock.t - 10000, 3600),
        vod(1, NOW - 86400),
    ]
    res, events = run(check_and_events())
    assert [i.url[-1] for i in res.items] == ["2", "3"]
    assert [e.type for e in events] == ["watch"] and len(events[0].queued) == 2
    ch = w.view().channels[0]
    assert {"2", "3", "4"} <= set(ch.seen) and "5" not in ch.seen
    assert ch.last_queued == 2 and ch.total_queued == 2
    # later the live one ended: it is queued now
    clock.t += LIVE_GRACE_S + 60
    res, _ = run(check_and_events())
    assert [i.url[-1] for i in res.items] == ["5"]


def test_permanent_refusals_are_seen_transient_retried(env):
    w, batch, clock, _ = env
    batch.vods = []
    run(w.add(WatchedChannelCreate(url=URL)))
    clock.t += 7200
    batch.vods = [vod(8, clock.t - 6000, 3600), vod(7, clock.t - 7000, 3600)]
    batch.fail = {"https://www.twitch.tv/videos/8": "vod_subscribers_only", "https://www.twitch.tv/videos/7": "no_internet"}
    run(w.check("twitch-streamer"))
    ch = w.view().channels[0]
    assert "8" in ch.seen and "7" not in ch.seen
    batch.fail = {}
    res = run(w.check("twitch-streamer"))
    assert [i.url[-1] for i in res.items] == ["7"]


def test_listing_error_is_recorded(env):
    w, batch, _, _ = env
    batch.listing_error = "no_internet"
    res = run(w.add(WatchedChannelCreate(url=URL)))
    assert res.error_code == "no_internet"
    ch = w.view().channels[0]
    assert ch.last_error == "no_internet" and not ch.seeded


def test_add_validation_patch_remove_and_persistence(env, tmp_path):
    w, batch, clock, bus = env
    with pytest.raises(EngineError) as e:
        run(w.add(WatchedChannelCreate(url="https://www.twitch.tv/videos/1")))
    assert e.value.code == "channel_not_found"
    run(w.add(WatchedChannelCreate(url=URL)))
    with pytest.raises(EngineError) as e:
        run(w.add(WatchedChannelCreate(url="twitch.tv/Streamer/videos")))
    assert e.value.code == "channel_exists"
    ch = w.patch("twitch-streamer", WatchedChannelPatch(enabled=False, fast_mode=True, template_id="tpl-1"))
    assert (ch.enabled, ch.fast_mode, ch.template_id) == (False, True, "tpl-1")
    assert w.template_for("twitch", "Streamer") == "tpl-1"
    ch = w.patch("twitch-streamer", WatchedChannelPatch(clear_fast_mode=True, clear_template=True))
    assert (ch.fast_mode, ch.template_id) == (None, None)
    again = Watcher(batch, lambda: AppSettings(), bus, path=tmp_path / "channels.json", clock=clock)  # type: ignore[arg-type]
    assert [c.id for c in again.view().channels] == ["twitch-streamer"]
    again.remove("twitch-streamer")
    assert again.view().channels == []


def test_check_due_respects_interval_and_disabled(env):
    w, batch, clock, _ = env
    run(w.add(WatchedChannelCreate(url=URL)))
    calls = []
    orig = batch.channel_vods

    async def counting(url, limit):
        calls.append(url)
        return await orig(url, limit)

    batch.channel_vods = counting
    clock.t += 30 * 60
    run(w.check_due())
    assert calls == []
    clock.t += 31 * 60
    run(w.check_due())
    assert len(calls) == 1
    w.patch("twitch-streamer", WatchedChannelPatch(enabled=False))
    clock.t += 2 * 3600
    run(w.check_due())
    assert len(calls) == 1
    assert w.view().next_check_at is None


def test_channels_api(client):
    body = client.get("/channels").json()
    assert body["channels"] == [] and body["interval_min"] == 60 and body["running"] is False
    r = client.post("/channels", json={"url": "https://vimeo.com/x"})
    assert r.status_code == 400 and r.json()["code"] == "unsupported_platform"
    assert client.delete("/channels/nope").json()["code"] == "channel_not_found"
