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
from pathlib import Path
from typing import Any

log = logging.getLogger(__name__)

GQL_URL = "https://gql.twitch.tv/gql"
# Public web client id used by Twitch's own player for comment queries.
CLIENT_ID = "kd1unb4b3q4t58fwlpcbzcbnm76a8fp"

_FIELDS = (
    "edges{cursor node{contentOffsetSeconds commenter{login displayName}"
    " message{fragments{text emote{emoteID}}}}} pageInfo{hasNextPage}"
)


def _query(video_id: str, cursor: str | None) -> str:
    arg = f'after:"{cursor}"' if cursor else "contentOffsetSeconds:0"
    return f'query{{video(id:"{video_id}"){{comments({arg}){{{_FIELDS}}}}}}}'


def _request(video_id: str, cursor: str | None, timeout: float) -> dict[str, Any]:
    body = json.dumps({"query": _query(video_id, cursor)}).encode()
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


def _parse(edges: list[dict[str, Any]]) -> list[dict[str, Any]]:
    out = []
    for edge in edges:
        node = edge.get("node") or {}
        fragments = (node.get("message") or {}).get("fragments") or []
        commenter = node.get("commenter") or {}
        out.append(
            {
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


def download_chat(
    video_id: str,
    dst: Path,
    duration_s: float | None,
    cancel: threading.Event,
    on_progress: Callable[[float], None] | None = None,
) -> Path:
    comments: list[dict[str, Any]] = []
    cursor: str | None = None
    while True:
        if cancel.is_set():
            raise InterruptedError("chat download cancelled")
        page = None
        for attempt in range(4):
            try:
                page = _request(video_id, cursor, timeout=20)
                break
            except (OSError, urllib.error.URLError) as exc:
                if attempt == 3:
                    raise
                log.debug("chat page retry %s: %s", attempt + 1, exc)
                time.sleep(1.5 * (attempt + 1))
        assert page is not None
        edges = page.get("edges") or []
        comments.extend(_parse(edges))
        if on_progress and duration_s and comments:
            on_progress(min(comments[-1]["t"] / duration_s, 1.0))
        if not edges or not (page.get("pageInfo") or {}).get("hasNextPage"):
            break
        cursor = edges[-1].get("cursor")
        if not cursor:
            break
    tmp = dst.with_suffix(".tmp")
    tmp.write_text(
        json.dumps({"platform": "twitch", "video_id": video_id, "comments": comments}, ensure_ascii=False),
        encoding="utf-8",
    )
    os.replace(tmp, dst)
    log.info("chat for %s: %d messages", video_id, len(comments))
    return dst
