"""Recognize Twitch / YouTube / Kick links without touching the network.

The app mirrors this logic in app/src/renderer/src/lib/platform.ts for instant
chip highlighting; this module is the source of truth for the engine.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from urllib.parse import parse_qs, urlsplit

from ..schemas import LinkKind, Platform

_YT_ID = re.compile(r"^[A-Za-z0-9_-]{11}$")
_TWITCH_RESERVED = {
    "directory", "videos", "settings", "subscriptions", "inventory", "wallet",
    "downloads", "jobs", "p", "search", "turbo", "drops", "friends", "messages",
}
_KICK_RESERVED = {"video", "categories", "browse", "following", "search", "dashboard", "terms-of-service"}
_TIMECODE = re.compile(r"^(?:(\d+)h)?(?:(\d+)m)?(?:(\d+(?:\.\d+)?)s?)?$")


@dataclass(frozen=True)
class PlatformMatch:
    platform: Platform
    kind: LinkKind
    video_id: str
    start_s: float | None = None


def parse_timecode(value: str | None) -> float | None:
    """'1h2m3s' / '2m' / '90' / '90s' / '1:02:03' -> seconds."""
    if not value:
        return None
    value = value.strip().lower()
    if ":" in value:
        try:
            parts = [float(p) for p in value.split(":")]
        except ValueError:
            return None
        seconds = 0.0
        for part in parts:
            seconds = seconds * 60 + part
        return seconds
    m = _TIMECODE.match(value)
    if not m or not any(m.groups()):
        return None
    h, mi, s = m.groups()
    return int(h or 0) * 3600 + int(mi or 0) * 60 + float(s or 0)


def _normalize(url: str) -> tuple[str, list[str], dict[str, list[str]], str] | None:
    url = url.strip()
    if not url or any(c.isspace() for c in url):
        return None
    if not re.match(r"^[a-z][a-z0-9+.-]*://", url, re.I):
        url = "https://" + url
    try:
        parts = urlsplit(url)
    except ValueError:
        return None
    if parts.scheme.lower() not in ("http", "https") or not parts.hostname:
        return None
    host = parts.hostname.lower()
    for prefix in ("www.", "m.", "music."):
        if host.startswith(prefix):
            host = host[len(prefix):]
    segments = [s for s in parts.path.split("/") if s]
    query = parse_qs(parts.query)
    if parts.fragment.startswith("t="):  # youtube #t=1m
        query.setdefault("t", [parts.fragment[2:]])
    return host, segments, query, parts.fragment


def _q(query: dict[str, list[str]], key: str) -> str | None:
    values = query.get(key)
    return values[0] if values else None


def _youtube(host: str, seg: list[str], query: dict[str, list[str]]) -> PlatformMatch | None:
    start = parse_timecode(_q(query, "t") or _q(query, "start"))
    video_id: str | None = None
    if host == "youtu.be":
        video_id = seg[0] if seg else None
    elif host in ("youtube.com", "youtube-nocookie.com"):
        if seg[:1] == ["watch"]:
            video_id = _q(query, "v")
        elif len(seg) >= 2 and seg[0] in ("live", "shorts", "embed", "v", "e"):
            video_id = seg[1]
    if video_id and _YT_ID.match(video_id):
        return PlatformMatch(Platform.youtube, LinkKind.video, video_id, start)
    if host == "youtube.com" and seg:
        # channel pages: /@handle, /channel/UC…, /c/name, /user/name (+ /streams, /videos …)
        if seg[0].startswith("@") and len(seg[0]) > 1:
            return PlatformMatch(Platform.youtube, LinkKind.channel, seg[0])
        if len(seg) >= 2 and seg[0] in ("channel", "c", "user"):
            return PlatformMatch(Platform.youtube, LinkKind.channel, f"{seg[0]}/{seg[1]}")
    return None


def _twitch(host: str, seg: list[str], query: dict[str, list[str]]) -> PlatformMatch | None:
    start = parse_timecode(_q(query, "t"))
    if host == "clips.twitch.tv":
        return PlatformMatch(Platform.twitch, LinkKind.clip, seg[0]) if seg else None
    if host == "player.twitch.tv":
        video = (_q(query, "video") or "").lstrip("v")
        if video.isdigit():
            return PlatformMatch(Platform.twitch, LinkKind.vod, video, start)
        channel = _q(query, "channel")
        return PlatformMatch(Platform.twitch, LinkKind.live, channel.lower()) if channel else None
    if host != "twitch.tv" or not seg:
        return None
    if seg[0] == "videos" and len(seg) >= 2:
        video = seg[1].lstrip("v")
        return PlatformMatch(Platform.twitch, LinkKind.vod, video, start) if video.isdigit() else None
    if len(seg) >= 3 and seg[1] in ("video", "v") and seg[2].isdigit():
        return PlatformMatch(Platform.twitch, LinkKind.vod, seg[2], start)
    if len(seg) >= 3 and seg[1] == "clip":
        return PlatformMatch(Platform.twitch, LinkKind.clip, seg[2])
    if seg[0].lower() in _TWITCH_RESERVED or not re.match(r"^\w{2,25}$", seg[0]):
        return None
    # twitch.tv/<ch> is the live page; with no VOD id we treat it as the channel (its past broadcasts)
    if len(seg) == 1 or (len(seg) == 2 and seg[1] in ("videos", "schedule", "about")):
        return PlatformMatch(Platform.twitch, LinkKind.channel, seg[0].lower())
    return None


def _kick(host: str, seg: list[str], query: dict[str, list[str]]) -> PlatformMatch | None:
    if host != "kick.com" or not seg:
        return None
    start = parse_timecode(_q(query, "t"))
    if seg[0] == "video" and len(seg) >= 2:
        return PlatformMatch(Platform.kick, LinkKind.vod, seg[1], start)
    if len(seg) >= 3 and seg[1] == "videos":
        return PlatformMatch(Platform.kick, LinkKind.vod, seg[2], start)
    if len(seg) >= 3 and seg[1] == "clips":
        return PlatformMatch(Platform.kick, LinkKind.clip, seg[2])
    if seg[0].lower() in _KICK_RESERVED:
        return None
    if len(seg) == 1:
        clip = _q(query, "clip")
        if clip:
            return PlatformMatch(Platform.kick, LinkKind.clip, clip)
        return PlatformMatch(Platform.kick, LinkKind.channel, seg[0].lower())
    if len(seg) == 2 and seg[1] == "videos":
        return PlatformMatch(Platform.kick, LinkKind.channel, seg[0].lower())
    return None


def channel_listing_urls(match: PlatformMatch) -> list[str]:
    """Pages yt-dlp reads a channel's past broadcasts from, best first."""
    name = match.video_id
    if match.platform == Platform.twitch:
        return [f"https://www.twitch.tv/{name}/videos?filter=archives&sort=time"]
    if match.platform == Platform.kick:
        return [f"https://kick.com/{name}/videos"]
    base = f"https://www.youtube.com/{name}"
    return [f"{base}/streams", f"{base}/videos"]  # past live streams first, uploads otherwise


def platform_of_host(url: str) -> Platform | None:
    norm = _normalize(url)
    if norm is None:
        return None
    host = norm[0]
    if host in ("youtu.be", "youtube.com", "youtube-nocookie.com"):
        return Platform.youtube
    if host == "twitch.tv" or host.endswith(".twitch.tv"):
        return Platform.twitch
    if host == "kick.com":
        return Platform.kick
    return None


def detect_platform(url: str) -> PlatformMatch | None:
    norm = _normalize(url)
    if norm is None:
        return None
    host, seg, query, _ = norm
    for matcher in (_youtube, _twitch, _kick):
        match = matcher(host, seg, query)
        if match:
            return match
    return None
