"""Channel listings and batch queueing, shared by the Source screen and the channel watcher.

A batch probes its links a few at a time (metadata only), then creates the projects in the given order, so
the download queue keeps that order. Downloads and analyses wait in their lanes like any other task
(tasks.LANES); `auto_analyze` chains the analysis after the download (main._chain_analysis).
"""

from __future__ import annotations

import asyncio
import logging

from ..errors import EngineError
from ..projects import ProjectStore
from ..schemas import (
    BatchItem,
    BatchRequest,
    BatchResponse,
    ChannelVod,
    ChannelVods,
    CreateFromUrlRequest,
    LinkInfo,
    LinkKind,
    SourceKind,
)
from ..source import ytdlp
from ..source.platforms import channel_listing_urls, detect_platform, platform_of_host
from ..source.service import SourceService
from ..tasks import run_in_thread

log = logging.getLogger(__name__)

PROBE_CONCURRENCY = 4
FAST_MODE_AUTO_S = 30 * 60  # mirror of app/store/source.ts FAST_MODE_AUTO_S


def fast_mode_for(choice: bool | None, duration_s: float | None) -> bool:
    return choice if choice is not None else (duration_s or 0) > FAST_MODE_AUTO_S


def pick_quality(link: LinkInfo, max_height: int) -> str:
    """Best quality up to max_height (4K is overkill for vertical clips), else the smallest there is."""
    if not link.qualities:
        raise EngineError("no_formats", "No downloadable video formats", 400)
    fitting = [q for q in link.qualities if q.height <= max_height]
    return (fitting[0] if fitting else link.qualities[-1]).id


class BatchService:
    def __init__(self, store: ProjectStore, source: SourceService) -> None:
        self.store = store
        self.source = source

    def existing(self) -> dict[tuple[str, str], str]:
        """(platform, video_id) -> project id of every link project."""
        found: dict[tuple[str, str], str] = {}
        for p in self.store.list():
            src = p.source
            if src.kind == SourceKind.url and src.platform and src.video_id:
                found.setdefault((src.platform.value, src.video_id), p.id)
        return found

    async def channel_vods(self, url: str, limit: int) -> ChannelVods:
        match = detect_platform(url)
        if match is None or match.kind != LinkKind.channel:
            if match is None and not platform_of_host(url):
                raise EngineError("unsupported_platform", f"Unsupported link: {url}", 400)
            raise EngineError("channel_not_found", f"Not a channel link: {url}", 400)
        pages = channel_listing_urls(match)
        read, entries = await run_in_thread(lambda _: ytdlp.list_channel_vods(pages, limit))
        have = self.existing()
        vods: list[ChannelVod] = []
        for e in entries:
            m = detect_platform(e["url"])
            vid = m.video_id if m else e["id"].lstrip("v")
            vods.append(ChannelVod(
                url=e["url"], video_id=vid, title=e["title"], duration_s=e["duration"],
                published_at=e["published_at"], thumbnail_url=e["thumbnail"],
                project_id=have.get((match.platform.value, vid)),
            ))
        return ChannelVods(platform=match.platform, channel=match.video_id, url=read, vods=vods)

    async def enqueue(self, req: BatchRequest) -> BatchResponse:
        urls = list(dict.fromkeys(u.strip() for u in req.urls if u.strip()))
        have = self.existing() if req.skip_existing else {}
        gate = asyncio.Semaphore(PROBE_CONCURRENCY)

        async def probe(url: str) -> LinkInfo | EngineError:
            async with gate:
                try:
                    return await self.source.probe_link(url)
                except EngineError as exc:
                    return exc

        probes = await asyncio.gather(*(probe(u) for u in urls))
        items: list[BatchItem] = []
        for url, link in zip(urls, probes):
            if isinstance(link, EngineError):
                items.append(BatchItem(url=url, status="failed", error_code=link.code, error_message=link.message))
                continue
            known = have.get((link.platform.value, link.video_id))
            if known:
                items.append(BatchItem(url=url, status="skipped", project_id=known))
                continue
            try:
                res = await self.source.create_from_url(CreateFromUrlRequest(
                    url=link.url, quality_id=pick_quality(link, req.max_height), auto_analyze=req.auto_analyze,
                    fast_mode=fast_mode_for(req.fast_mode, link.duration_s),
                ))
            except EngineError as exc:
                items.append(BatchItem(url=url, status="failed", error_code=exc.code, error_message=exc.message))
                continue
            have[(link.platform.value, link.video_id)] = res.project.id
            items.append(BatchItem(url=url, status="queued", project_id=res.project.id, task=res.task))
        log.info("batch: %d queued, %d skipped, %d failed", *(sum(i.status == s for i in items)
                                                             for s in ("queued", "skipped", "failed")))
        return BatchResponse(items=items)
