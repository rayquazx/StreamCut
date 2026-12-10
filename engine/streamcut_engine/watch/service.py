"""Channel watcher: <data dir>/channels.json (override: STREAMCUT_CHANNELS_FILE).

While the app runs (or sits in the tray) a loop checks every enabled channel each `watch_interval_min`:
it reads the channel's latest broadcasts (flat listing, nothing downloaded) and queues the new ones
through BatchService, like a batch pasted by hand (download -> analysis in the job queue).

"New" = not in `seen`. When a channel is added, the VODs it already has are marked seen (only
`import_latest` of them are queued), so adding a channel never pulls its whole backlog. A VOD that still
looks live (it ended less than LIVE_GRACE_S ago) is left for the next check: its recording is not complete.
VODs that cannot be downloaded for good (private, sub-only, ...) are marked seen; network trouble is not,
so they are tried again next time.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import re
import time
from collections.abc import Callable
from pathlib import Path

from ..analysis.cache import write_json_atomic
from ..batch.service import BatchService
from ..errors import EngineError
from ..events import EventBus
from ..models import data_dir
from ..schemas import (
    AppSettings,
    BatchItem,
    BatchRequest,
    LinkKind,
    WatchCheckResult,
    WatchedChannel,
    WatchedChannelCreate,
    WatchedChannelPatch,
    WatchView,
    WsWatch,
)
from ..source.platforms import detect_platform, platform_of_host

log = logging.getLogger(__name__)

LISTING_LIMIT = 10        # broadcasts read per check (a channel rarely streams more between checks)
SEEN_KEEP = 500
LIVE_GRACE_S = 20 * 60    # ended less than this ago: probably still live, the recording is incomplete
STARTUP_DELAY_S = 60      # let the app settle (resumed downloads, analyses) before the first check
TICK_S = 60
MAX_CHANNELS = 100
# refusals that will not change by trying again: the VOD is marked seen
PERMANENT = {
    "vod_private", "vod_subscribers_only", "vod_age_restricted", "vod_not_found", "live_not_supported",
    "no_formats", "quality_unavailable", "invalid_url", "unsupported_platform", "channel_link",
}


def channels_file() -> Path:
    env = os.environ.get("STREAMCUT_CHANNELS_FILE")
    return Path(env) if env else data_dir() / "channels.json"


def channel_id(platform: str, channel: str) -> str:
    slug = re.sub(r"[^\w.-]+", "_", channel.lower(), flags=re.UNICODE).strip("._")[:64] or "channel"
    return f"{platform}-{slug}"


class Watcher:
    def __init__(self, batch: BatchService, settings: Callable[[], AppSettings], events: EventBus,
                 path: Path | None = None, clock: Callable[[], float] = time.time) -> None:
        self.batch = batch
        self.settings = settings
        self.events = events
        self.path = path or channels_file()
        self.clock = clock
        self._lock = asyncio.Lock()
        self._task: asyncio.Task[None] | None = None
        self._channels = self._read()

    # --- storage -----------------------------------------------------------
    def _read(self) -> list[WatchedChannel]:
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
            return [WatchedChannel.model_validate(c) for c in raw.get("channels", [])]
        except FileNotFoundError:
            return []
        except (ValueError, OSError) as exc:  # broken file: start empty, keep the file for a look
            log.warning("channels file unreadable (%s), starting with no channels", exc)
            return []

    def _save(self) -> None:
        write_json_atomic(self.path, {"channels": [c.model_dump(mode="json") for c in self._channels]})

    def _get(self, cid: str) -> WatchedChannel:
        for c in self._channels:
            if c.id == cid:
                return c
        raise EngineError("channel_not_found", f"Channel {cid} is not watched", 404)

    # --- view / edit -------------------------------------------------------
    def view(self) -> WatchView:
        interval = self.settings().watch_interval_min * 60
        due = [(c.last_checked or self.clock()) + interval for c in self._channels if c.enabled]
        return WatchView(channels=list(self._channels), interval_min=interval // 60,
                         running=self._task is not None and not self._task.done(),
                         next_check_at=min(due) if due else None)

    async def add(self, req: WatchedChannelCreate) -> WatchCheckResult:
        match = detect_platform(req.url)
        if match is None or match.kind != LinkKind.channel:
            if match is None and not platform_of_host(req.url):
                raise EngineError("unsupported_platform", f"Unsupported link: {req.url}", 400)
            raise EngineError("channel_not_found", f"Not a channel link: {req.url}", 400)
        cid = channel_id(match.platform.value, match.video_id)
        if any(c.id == cid for c in self._channels):
            raise EngineError("channel_exists", "This channel is already watched", 409)
        if len(self._channels) >= MAX_CHANNELS:
            raise EngineError("too_many_channels", "Too many watched channels", 400, params={"max": MAX_CHANNELS})
        ch = WatchedChannel(
            id=cid, url=req.url.strip(), platform=match.platform, channel=match.video_id, added_at=self.clock(),
            min_duration_min=req.min_duration_min, auto_analyze=req.auto_analyze, fast_mode=req.fast_mode,
        )
        self._channels.append(ch)
        self._save()
        log.info("watching %s", cid)
        return await self.check(cid, import_latest=req.import_latest)

    def patch(self, cid: str, req: WatchedChannelPatch) -> WatchedChannel:
        ch = self._get(cid)
        data = req.model_dump(exclude_unset=True, exclude={"clear_fast_mode", "clear_template"})
        for key, value in data.items():
            if value is not None:
                setattr(ch, key, value)
        if req.clear_fast_mode:
            ch.fast_mode = None
        if req.clear_template:
            ch.template_id = None
        self._save()
        return ch

    def remove(self, cid: str) -> None:
        self._get(cid)
        self._channels = [c for c in self._channels if c.id != cid]
        self._save()

    def template_for(self, platform: str | None, channel: str | None) -> str | None:
        """The look to apply to a new project of this channel (Phase 5 templates)."""
        if not platform or not channel:
            return None
        cid = channel_id(platform, channel)
        return next((c.template_id for c in self._channels if c.id == cid), None)

    # --- checks ------------------------------------------------------------
    async def check(self, cid: str, import_latest: int = 0) -> WatchCheckResult:
        async with self._lock:
            return await self._check(self._get(cid), import_latest)

    async def check_all(self) -> list[WatchCheckResult]:
        return [await self.check(c.id) for c in list(self._channels) if c.enabled]

    async def _check(self, ch: WatchedChannel, import_latest: int) -> WatchCheckResult:
        now = self.clock()
        ch.last_checked = now
        try:
            listing = await self.batch.channel_vods(ch.url, max(LISTING_LIMIT, import_latest))
        except EngineError as exc:
            ch.last_error = exc.code
            self._save()
            log.warning("watch %s: %s", ch.id, exc.message)
            return WatchCheckResult(channel_id=ch.id, error_code=exc.code)
        ch.last_error = None
        seen = set(ch.seen)
        fresh = [v for v in listing.vods if v.video_id not in seen]
        if not ch.seeded:
            # what the channel already had when it was added: known, not imported (but the newest
            # `import_latest`, which the user asked for)
            wanted = {v.video_id for v in listing.vods[:import_latest]}
            for v in fresh:
                if v.video_id not in wanted:
                    seen.add(v.video_id)
            fresh = [v for v in fresh if v.video_id in wanted]
            ch.seeded = True
        queue: list[str] = []
        ids: dict[str, str] = {}
        for v in reversed(fresh):  # oldest first: they finish in stream order
            if v.duration_s is not None and v.duration_s < ch.min_duration_min * 60:
                seen.add(v.video_id)
                continue
            if v.published_at and v.duration_s and v.published_at + v.duration_s > now - LIVE_GRACE_S:
                continue  # probably still live: next check
            if v.project_id:
                seen.add(v.video_id)
                continue
            queue.append(v.url)
            ids[v.url] = v.video_id
        items: list[BatchItem] = []
        if queue:
            res = await self.batch.enqueue(BatchRequest(urls=queue, auto_analyze=ch.auto_analyze, fast_mode=ch.fast_mode))
            items = res.items
            for item in items:
                if item.status != "failed" or (item.error_code in PERMANENT):
                    seen.add(ids.get(item.url, item.url))
        queued = [i for i in items if i.status == "queued"]
        ch.last_queued = len(queued)
        ch.total_queued += len(queued)
        ch.seen = (ch.seen + sorted(seen - set(ch.seen)))[-SEEN_KEEP:]
        self._save()
        if queued:
            log.info("watch %s: queued %d new VOD(s)", ch.id, len(queued))
            self.events.publish(WsWatch(channel_id=ch.id, channel=ch.channel, platform=ch.platform, queued=queued))
        return WatchCheckResult(channel_id=ch.id, items=items)

    # --- loop --------------------------------------------------------------
    def start(self) -> None:
        if os.environ.get("STREAMCUT_OFFLINE") == "1":
            log.info("channel watcher off (STREAMCUT_OFFLINE)")
            return
        self._task = asyncio.create_task(self._run())

    async def stop(self) -> None:
        if self._task is not None:
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass  # expected: we cancelled it
            self._task = None

    async def _run(self) -> None:
        await asyncio.sleep(STARTUP_DELAY_S)
        while True:
            try:
                await self.check_due()
            except Exception:  # noqa: BLE001 - one bad check must not end the watcher
                log.exception("channel watcher check failed")
            await asyncio.sleep(TICK_S)

    async def check_due(self) -> None:
        interval = self.settings().watch_interval_min * 60
        for ch in list(self._channels):
            if ch.enabled and (ch.last_checked is None or self.clock() - ch.last_checked >= interval):
                await self.check(ch.id)
