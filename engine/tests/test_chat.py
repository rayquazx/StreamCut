"""Twitch chat replay: parallel segments, joins without gaps or duplicates, throttled empty pages."""

from __future__ import annotations

import json
import threading
from pathlib import Path

import pytest

from streamcut_engine.source import chat

PAGE = 50


class FakeGql:
    """Comments every 0.5 s; cursor = index of the next comment; offset pages start ~2 s early like Twitch."""

    def __init__(self, duration: float, throttle_every: int = 0, fail_at: float | None = None) -> None:
        self.comments = [
            {"id": f"c{i}", "t": i * 0.5, "user": f"u{i % 7}", "text": "KEKW" if i % 3 else "hi"}
            for i in range(int(duration * 2))
        ]
        self.calls = 0
        self.throttle_every = throttle_every
        self.fail_at = fail_at
        self.lock = threading.Lock()

    def __call__(self, video_id: str, cursor: str | None, timeout: float, offset: float = 0.0) -> dict:
        with self.lock:
            self.calls += 1
            calls = self.calls
        if cursor is None:
            start = next((i for i, c in enumerate(self.comments) if c["t"] >= offset - 2), len(self.comments))
        else:
            start = int(cursor)
            if self.throttle_every and calls % self.throttle_every == 0:
                return {"edges": [], "pageInfo": {"hasNextPage": False}}
        if self.fail_at is not None and start < len(self.comments) and self.comments[start]["t"] >= self.fail_at:
            raise RuntimeError("twitch gql: boom")
        page = self.comments[start:start + PAGE]
        edges = [
            {
                "cursor": str(start + k + 1),
                "node": {
                    "id": c["id"],
                    "contentOffsetSeconds": c["t"],
                    "commenter": {"login": c["user"]},
                    "message": {"fragments": [{"text": c["text"], "emote": {"emoteID": "1"} if c["text"] == "KEKW" else None}]},
                },
            }
            for k, c in enumerate(page)
        ]
        return {"edges": edges, "pageInfo": {"hasNextPage": start + PAGE < len(self.comments)}}


def _load(path: Path) -> list[dict]:
    return json.loads(path.read_text(encoding="utf-8"))["comments"]


def test_segments_split_long_vods_only():
    assert chat.segments(None) == [(0.0, float("inf"))]
    assert chat.segments(300) == [(0.0, float("inf"))]
    parts = chat.segments(8622)
    assert len(parts) == chat.SEGMENTS
    assert parts[0][0] == 0 and parts[-1][1] == float("inf")
    assert all(a[1] == b[0] for a, b in zip(parts, parts[1:]))


def test_parallel_download_has_every_message_once(tmp_path, monkeypatch):
    fake = FakeGql(duration=3600)
    monkeypatch.setattr(chat, "_request", fake)
    seen: list[tuple[float, int]] = []
    dst = chat.download_chat("1", tmp_path / "chat.json", 3600, threading.Event(), lambda f, n: seen.append((f, n)))
    got = _load(dst)
    assert [c["t"] for c in got] == [c["t"] for c in fake.comments]
    assert got[0] == {"t": 0.0, "user": "u0", "text": "hi", "emotes": []}  # ids stay out of chat.json
    assert got[1]["emotes"] == ["KEKW"]
    assert seen[-1] == (1.0, len(fake.comments))
    assert all(0 <= f <= 1 for f, _ in seen)


def test_throttled_empty_pages_are_retried_not_taken_as_the_end(tmp_path, monkeypatch):
    fake = FakeGql(duration=1800, throttle_every=5)
    monkeypatch.setattr(chat, "_request", fake)
    monkeypatch.setattr(chat, "EMPTY_PAUSE_S", 0.0)  # no real pauses
    dst = chat.download_chat("1", tmp_path / "chat.json", 1800, threading.Event())
    assert len(_load(dst)) == len(fake.comments)


def test_a_failed_segment_fails_the_chat(tmp_path, monkeypatch):
    monkeypatch.setattr(chat, "_request", FakeGql(duration=3600, fail_at=2000))
    with pytest.raises(RuntimeError):
        chat.download_chat("1", tmp_path / "chat.json", 3600, threading.Event())
    assert not (tmp_path / "chat.json").exists()


def test_cancel_stops_the_download(tmp_path, monkeypatch):
    monkeypatch.setattr(chat, "_request", FakeGql(duration=3600))
    cancel = threading.Event()
    cancel.set()
    with pytest.raises(InterruptedError):
        chat.download_chat("1", tmp_path / "chat.json", 3600, cancel)
    assert not (tmp_path / "chat.json").exists()
