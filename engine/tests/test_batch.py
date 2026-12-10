"""Channel listings and batches: no network (yt-dlp and the probe are faked)."""

import asyncio

import pytest

from streamcut_engine.batch.service import BatchService, fast_mode_for, pick_quality
from streamcut_engine.errors import EngineError
from streamcut_engine.projects import ProjectStore
from streamcut_engine.schemas import (
    BatchRequest,
    LinkInfo,
    LinkKind,
    Platform,
    ProjectMetadata,
    ProjectSource,
    ProjectTaskResponse,
    QualityOption,
    SourceKind,
    TaskInfo,
)
from streamcut_engine.source import ytdlp
from streamcut_engine.source.platforms import detect_platform


def _link(url: str, duration: float = 3600.0) -> LinkInfo:
    m = detect_platform(url)
    assert m is not None
    return LinkInfo(
        url=url, platform=m.platform, kind=m.kind, video_id=m.video_id, title=f"VOD {m.video_id}",
        duration_s=duration,
        qualities=[
            QualityOption(id="q2160", label="2160p", height=2160),
            QualityOption(id="q1080", label="1080p60", height=1080, fps=60),
            QualityOption(id="q720", label="720p", height=720),
        ],
    )


class FakeSource:
    def __init__(self, store: ProjectStore, fail: dict[str, str] | None = None):
        self.store = store
        self.fail = fail or {}
        self.created: list = []

    async def probe_link(self, url):
        if url in self.fail:
            raise EngineError(self.fail[url], "nope", 400)
        return _link(url, duration=600.0 if "short" in url else 3600.0)

    async def create_from_url(self, req):
        self.created.append(req)
        link = _link(req.url)
        p = self.store.create(link.title, ProjectSource(kind=SourceKind.url, url=req.url, platform=link.platform,
                                                        video_id=link.video_id), ProjectMetadata(title=link.title))
        return ProjectTaskResponse(project=p, task=TaskInfo(id=f"t{len(self.created)}", kind="download", ref=p.id,
                                                                     status="queued", progress=0, created_at=0))


@pytest.fixture
def store(projects_dir):
    return ProjectStore(projects_dir)


def test_pick_quality_and_fast_mode():
    link = _link("https://www.twitch.tv/videos/1")
    assert pick_quality(link, 1080) == "q1080"
    assert pick_quality(link, 480) == "q720"  # nothing fits: the smallest there is
    assert fast_mode_for(None, 31 * 60) is True
    assert fast_mode_for(None, 10 * 60) is False
    assert fast_mode_for(False, 5 * 3600) is False


def test_enqueue_keeps_order_skips_known_and_reports_failures(store):
    src = FakeSource(store, fail={"https://www.twitch.tv/videos/3": "vod_private"})
    svc = BatchService(store, src)  # type: ignore[arg-type]
    first = asyncio.run(svc.enqueue(BatchRequest(urls=["https://www.twitch.tv/videos/1"])))
    assert [i.status for i in first.items] == ["queued"]

    res = asyncio.run(svc.enqueue(BatchRequest(urls=[
        "https://www.twitch.tv/videos/2?short",
        "https://www.twitch.tv/videos/1",  # already a project
        "https://www.twitch.tv/videos/3",
        "https://www.twitch.tv/videos/4",
        "https://www.twitch.tv/videos/4",  # duplicate in the same paste
    ])))
    assert [i.status for i in res.items] == ["queued", "skipped", "failed", "queued"]
    assert res.items[1].project_id == first.items[0].project_id
    assert res.items[2].error_code == "vod_private"
    assert res.items[0].task is not None
    # created in paste order, best <=1080p, fast mode by length
    assert [r.url for r in src.created[1:]] == ["https://www.twitch.tv/videos/2?short", "https://www.twitch.tv/videos/4"]
    assert [r.quality_id for r in src.created] == ["q1080"] * 3
    assert [r.fast_mode for r in src.created[1:]] == [False, True]
    assert all(r.auto_analyze for r in src.created)


def test_enqueue_without_skip_creates_again(store):
    src = FakeSource(store)
    svc = BatchService(store, src)  # type: ignore[arg-type]
    asyncio.run(svc.enqueue(BatchRequest(urls=["https://www.twitch.tv/videos/1"])))
    res = asyncio.run(svc.enqueue(BatchRequest(urls=["https://www.twitch.tv/videos/1"], skip_existing=False)))
    assert res.items[0].status == "queued"


def test_channel_vods_marks_imported(store, monkeypatch):
    src = FakeSource(store)
    svc = BatchService(store, src)  # type: ignore[arg-type]
    asyncio.run(svc.enqueue(BatchRequest(urls=["https://www.twitch.tv/videos/222"])))
    seen_pages = []

    def fake_list(pages, limit):
        seen_pages.append((pages, limit))
        return pages[0], [
            {"url": "https://www.twitch.tv/videos/333", "id": "v333", "title": "New", "duration": 7200.0,
             "published_at": 1765000000.0, "thumbnail": None},
            {"url": "https://www.twitch.tv/videos/222", "id": "v222", "title": "Old", "duration": 3600.0,
             "published_at": 1764000000.0, "thumbnail": "https://x/t.jpg"},
        ]

    monkeypatch.setattr(ytdlp, "list_channel_vods", fake_list)
    res = asyncio.run(svc.channel_vods("https://twitch.tv/SomeStreamer", 2))
    assert seen_pages == [(["https://www.twitch.tv/somestreamer/videos?filter=archives&sort=time"], 2)]
    assert (res.platform, res.channel) == (Platform.twitch, "somestreamer")
    assert [v.video_id for v in res.vods] == ["333", "222"]
    assert res.vods[0].project_id is None
    assert res.vods[1].project_id is not None


def test_channel_vods_rejects_non_channel(store):
    svc = BatchService(store, FakeSource(store))  # type: ignore[arg-type]
    with pytest.raises(EngineError) as e:
        asyncio.run(svc.channel_vods("https://www.twitch.tv/videos/1", 5))
    assert e.value.code == "channel_not_found"
    with pytest.raises(EngineError) as e:
        asyncio.run(svc.channel_vods("https://vimeo.com/x", 5))
    assert e.value.code == "unsupported_platform"


class _FakeYDL:
    pages: dict = {}

    def __init__(self, opts):
        assert opts["noplaylist"] is False and opts["extract_flat"] == "in_playlist"
        self.limit = opts["playlistend"]

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def extract_info(self, url, download=False):
        page = self.pages[url]
        if isinstance(page, Exception):
            raise page
        return page


def test_list_channel_vods_flat_entries_and_fallback(monkeypatch):
    class Lib:
        YoutubeDL = _FakeYDL

    monkeypatch.setattr(ytdlp, "_require", lambda: Lib)
    _FakeYDL.pages = {
        "https://www.youtube.com/@x/streams": {"_type": "playlist", "entries": []},
        "https://www.youtube.com/@x/videos": {"_type": "playlist", "entries": [
            {"ie_key": "Youtube", "id": "aaaaaaaaaaa", "title": "Live now", "live_status": "is_live"},
            {"ie_key": "Youtube", "id": "bbbbbbbbbbb", "title": "Yesterday", "duration": 5400,
             "upload_date": "20261201", "thumbnails": [{"url": "s"}, {"url": "big"}]},
            {"url": "https://www.youtube.com/watch?v=ccccccccccc", "id": "ccccccccccc", "title": "Older",
             "timestamp": 1764000000},
        ]},
    }
    page, vods = ytdlp.list_channel_vods(
        ["https://www.youtube.com/@x/streams", "https://www.youtube.com/@x/videos"], 5)
    assert page.endswith("/videos")
    assert [v["url"] for v in vods] == [
        "https://www.youtube.com/watch?v=bbbbbbbbbbb", "https://www.youtube.com/watch?v=ccccccccccc"]
    assert vods[0]["thumbnail"] == "big"
    assert vods[0]["published_at"] == 1796083200.0  # 2026-12-01 UTC
    assert vods[1]["published_at"] == 1764000000.0


def test_list_channel_vods_unsupported(monkeypatch):
    class Lib:
        YoutubeDL = _FakeYDL

    monkeypatch.setattr(ytdlp, "_require", lambda: Lib)
    _FakeYDL.pages = {"https://kick.com/x/videos": Exception("ERROR: Unsupported URL: https://kick.com/x/videos")}
    with pytest.raises(EngineError) as e:
        ytdlp.list_channel_vods(["https://kick.com/x/videos"], 5)
    assert e.value.code == "channel_listing_unsupported"


def test_metadata_helpers():
    assert ytdlp.category_of({"game": "Elden Ring"}) == "Elden Ring"
    assert ytdlp.category_of({"categories": ["Gaming"]}) is None
    assert ytdlp.category_of({"categories": ["Just Chatting"]}) == "Just Chatting"
    assert ytdlp.published_at({"release_timestamp": 5}) == 5.0
    assert ytdlp.published_at({"upload_date": "bad"}) is None


def test_link_kind_channel_in_schema():
    assert LinkKind.channel.value == "channel"


def test_batch_api_validates(client):
    assert client.post("/batch", json={"urls": []}).status_code == 422
    r = client.post("/channels/vods", json={"url": "https://www.twitch.tv/videos/1"})
    assert r.status_code == 400
    assert r.json()["code"] == "channel_not_found"
