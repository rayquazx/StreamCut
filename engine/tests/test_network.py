"""Real network calls (yt-dlp, Twitch GQL). Opt-in: npm run test:engine -- -m network"""

import threading

import pytest

from streamcut_engine.errors import EngineError
from streamcut_engine.schemas import Platform
from streamcut_engine.source import ytdlp
from streamcut_engine.source.platforms import detect_platform

pytestmark = pytest.mark.network

# "Me at the zoo" - the first YouTube video, 19 s, stable for years.
YOUTUBE_SHORT = "https://www.youtube.com/watch?v=jNQXAC9IVRw"


def test_youtube_probe():
    info = ytdlp.probe_url(YOUTUBE_SHORT, detect_platform(YOUTUBE_SHORT))
    assert info.platform == Platform.youtube
    assert info.title
    assert info.duration_s and 15 < info.duration_s < 25
    assert info.qualities
    assert info.qualities[0].size_bytes


def test_youtube_download_small(tmp_path):
    info = ytdlp.probe_url(YOUTUBE_SHORT, detect_platform(YOUTUBE_SHORT))
    q = info.qualities[-1]
    seen = []
    path = ytdlp.download(
        YOUTUBE_SHORT, q.id, tmp_path, None, q.size_bytes, threading.Event(), lambda f, t, s: seen.append(f)
    )
    assert path.is_file() and path.stat().st_size > 10_000
    assert seen and max(seen) == pytest.approx(1.0, abs=0.05)


def test_youtube_missing_video():
    url = "https://www.youtube.com/watch?v=xxxxxxxxxxx"
    with pytest.raises(EngineError) as e:
        ytdlp.probe_url(url, detect_platform(url))
    assert e.value.code in ("vod_not_found", "vod_private", "ytdlp_failed")


def _recent_twitch_vod() -> str:
    import json
    import urllib.request

    from streamcut_engine.source import chat

    q = 'query{user(login:"twitch"){videos(first:1){edges{node{id}}}}}'
    req = urllib.request.Request(
        chat.GQL_URL,
        data=json.dumps({"query": q}).encode(),
        headers={"Client-Id": "kimne78kx3ncx6brgo4mv6wki5h1ko", "Content-Type": "application/json"},
    )
    data = json.loads(urllib.request.urlopen(req, timeout=15).read())
    edges = data["data"]["user"]["videos"]["edges"]
    if not edges:
        pytest.skip("no public VOD on the twitch channel right now")
    return edges[0]["node"]["id"]


def test_twitch_chat_pages():
    from streamcut_engine.source import chat

    vid = _recent_twitch_vod()
    first = chat._request(vid, None, 15)
    comments = chat._parse(first["edges"])
    assert comments and {"t", "user", "text", "emotes"} <= comments[0].keys()
    if first["pageInfo"]["hasNextPage"]:
        second = chat._request(vid, first["edges"][-1]["cursor"], 15)
        assert chat._parse(second["edges"])[0]["t"] >= comments[0]["t"]
