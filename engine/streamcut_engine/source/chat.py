"""Twitch VOD chat replay via the public GQL endpoint (best effort, stdlib only).

Output (chat.json) is consumed by the chat signal in stage 3:
{"platform": "twitch", "video_id": "...", "comments": [{"t": 12.3, "user": "...", "text": "...", "emotes": ["KEKW"]}]}
"""

from __future__ import annotations

import json
import logging
import os
import threading
import time
import urllib.error
import urllib.request
from collections.abc import Callable
from concurrent.futures import FIRST_EXCEPTION, ThreadPoolExecutor, wait
from pathlib import Path
from typing import Any

log = logging.getLogger(__name__)

GQL_URL = "https://gql.twitch.tv/gql"
# Public web client id used by Twitch's own player for comment queries.
CLIENT_ID = "kd1unb4b3q4t58fwlpcbzcbnm76a8fp"

_FIELDS = (
    "edges{cursor node{id contentOffsetSeconds commenter{login displayName}"
    " message{fragments{text emote{emoteID}}}}} pageInfo{hasNextPage}"
)


# A long VOD's chat is fetched as this many time segments in parallel: the GQL API serves
# ~50-100 messages per request, so one sequential cursor took ~8 min for 55k messages.
SEGMENTS = 6
MIN_SEGMENT_S = 600.0
ATTEMPTS = 5
# Under load Twitch answers with an empty page and hasNextPage=false instead of an error.
# Mid-chat that is never the real end (an empty stretch of chat just yields later messages).
EMPTY_RETRIES = 8
EMPTY_PAUSE_S = 2.0  # x retry number, at most 10 s


def _query(video_id: str, cursor: str | None, offset: float = 0.0) -> str:
    arg = f'after:"{cursor}"' if cursor else f"contentOffsetSeconds:{int(offset)}"
    return f'query{{video(id:"{video_id}"){{comments({arg}){{{_FIELDS}}}}}}}'


def _request(video_id: str, cursor: str | None, timeout: float, offset: float = 0.0) -> dict[str, Any]:
    body = json.dumps({"query": _query(video_id, cursor, offset)}).encode()
    req = urllib.request.Request(
        GQL_URL,
        data=body,
        headers={"Client-Id": CLIENT_ID, "Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:  # noqa: S310 - fixed https URL
        data = json.loads(resp.read().decode("utf-8"))
    if data.get("errors"):
        raise RuntimeError(f"twitch gql: {data['errors']}")
    video = (data.get("data") or {}).get("video")
    if not video or not video.get("comments"):
        raise RuntimeError("twitch gql: no comments for this video")
    return video["comments"]


def _parse(edges: list[dict[str, Any]], with_id: bool = False) -> list[dict[str, Any]]:
    out = []
    for edge in edges:
        node = edge.get("node") or {}
        fragments = (node.get("message") or {}).get("fragments") or []
        commenter = node.get("commenter") or {}
        item = {} if not with_id else {"id": node.get("id") or edge.get("cursor") or ""}
        out.append(
            item | {
                "t": float(node.get("contentOffsetSeconds") or 0),
                "user": commenter.get("login") or commenter.get("displayName") or "",
                "text": "".join(f.get("text") or "" for f in fragments),
                "emotes": [f.get("text") for f in fragments if f.get("emote")],
            }
        )
    return out


def has_chat(video_id: str, timeout: float = 6.0) -> bool:
    try:
        comments = _request(video_id, None, timeout)
    except (OSError, urllib.error.URLError, RuntimeError, ValueError) as exc:
        log.info("chat probe for %s failed: %s", video_id, exc)
        return False
    return bool(comments.get("edges"))


def segments(duration_s: float | None, n: int = SEGMENTS) -> list[tuple[float, float]]:
    """[start, end) time ranges, the last one open-ended (chat may run past the probed duration)."""
    if not duration_s or duration_s <= 0:
        return [(0.0, float("inf"))]
    n = max(1, min(n, int(duration_s // MIN_SEGMENT_S) or 1))
    step = duration_s / n
    bounds = [round(i * step) for i in range(n)]
    return [(float(b), float(bounds[i + 1]) if i + 1 < n else float("inf")) for i, b in enumerate(bounds)]


def _page(video_id: str, cursor: str | None, offset: float, stop: threading.Event) -> dict[str, Any]:
    for attempt in range(ATTEMPTS):
        if stop.is_set():
            raise InterruptedError("chat download cancelled")
        try:
            return _request(video_id, cursor, timeout=20, offset=offset)
        except (OSError, urllib.error.URLError) as exc:  # HTTPError 429 / 5xx included
            if attempt == ATTEMPTS - 1:
                raise
            log.debug("chat page retry %s: %s", attempt + 1, exc)
            if stop.wait(1.5 * (attempt + 1) ** 2):
                raise InterruptedError("chat download cancelled") from None
    raise AssertionError("unreachable")


def _fetch_segment(
    video_id: str, start: float, end: float, stop: threading.Event, on_page: Callable[[float, int], None]
) -> list[dict[str, Any]]:
    """Comments with start <= t < end (the first segment keeps everything before `end`)."""
    out: list[dict[str, Any]] = []
    cursor: str | None = None
    empty = 0
    while True:
        page = _page(video_id, cursor, start, stop)
        edges = page.get("edges") or []
        if not edges and cursor is not None and empty < EMPTY_RETRIES:
            empty += 1  # throttled: same cursor again after a pause
            log.debug("chat segment %.0f: empty page, retry %d", start, empty)
            if stop.wait(min(EMPTY_PAUSE_S * empty, 10.0)):
                raise InterruptedError("chat download cancelled")
            continue
        if not edges and cursor is not None and end != float("inf"):
            raise RuntimeError(f"twitch gql: chat segment {start:.0f}-{end:.0f} s stopped early (throttled)")
        empty = 0
        items = _parse(edges, with_id=True)
        if items:
            out.extend(c for c in items if c["t"] < end and (start == 0 or c["t"] >= start))
            on_page(min(items[-1]["t"], end), len(out))
        if not edges or items and items[-1]["t"] >= end or not (page.get("pageInfo") or {}).get("hasNextPage"):
            break
        cursor = edges[-1].get("cursor")
        if not cursor:
            break
    return out


def download_chat(
    video_id: str,
    dst: Path,
    duration_s: float | None,
    cancel: threading.Event,
    on_progress: Callable[[float, int], None] | None = None,
) -> Path:
    """Download the whole chat replay into dst. on_progress(fraction 0..1, messages so far)."""
    parts = segments(duration_s)
    reached = [start for start, _ in parts]
    counts = [0] * len(parts)
    lock = threading.Lock()
    logged = [0]
    started = time.monotonic()

    def report(i: int, t: float, n: int) -> None:
        with lock:
            reached[i], counts[i] = max(reached[i], t), n
            total = sum(counts)
            frac = 0.0
            if duration_s:
                done = sum(min(r, duration_s) - s for r, (s, _) in zip(reached, parts, strict=True))
                frac = max(0.0, min(done / duration_s, 1.0))
            step = int(frac * 10)
            if step > logged[0]:
                logged[0] = step
                log.info("chat %s: %d%% · %d messages", video_id, step * 10, total)
        if on_progress:
            on_progress(frac, total)

    stop = threading.Event()  # set on cancel or when a segment fails: the others stop early

    def watch() -> None:
        while not stop.wait(0.2):
            if cancel.is_set():
                stop.set()

    threading.Thread(target=watch, daemon=True).start()
    try:
        with ThreadPoolExecutor(max_workers=len(parts), thread_name_prefix="chat") as pool:
            futures = [
                pool.submit(_fetch_segment, video_id, s, e, stop, lambda t, n, i=i: report(i, t, n))
                for i, (s, e) in enumerate(parts)
            ]
            done, _ = wait(futures, return_when=FIRST_EXCEPTION)
            if any(f.exception() for f in done):
                stop.set()
            results = [f.result() for f in futures]  # raises the first failure: chat is all or nothing
    finally:
        stop.set()  # also ends the watcher
    if cancel.is_set():
        raise InterruptedError("chat download cancelled")
    seen: set[str] = set()
    comments: list[dict[str, Any]] = []
    for part in results:
        for c in part:
            cid = c.pop("id")
            if cid and cid in seen:
                continue
            seen.add(cid)
            comments.append(c)
    comments.sort(key=lambda c: c["t"])
    tmp = dst.with_suffix(".tmp")
    tmp.write_text(
        json.dumps({"platform": "twitch", "video_id": video_id, "comments": comments}, ensure_ascii=False),
        encoding="utf-8",
    )
    os.replace(tmp, dst)
    log.info("chat for %s: %d messages in %.1f s (%d segments)", video_id, len(comments),
             time.monotonic() - started, len(parts))
    if on_progress:
        on_progress(1.0, len(comments))
    return dst
