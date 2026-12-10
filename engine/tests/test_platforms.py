import pytest

from streamcut_engine.schemas import LinkKind, Platform
from streamcut_engine.source.platforms import (
    channel_listing_urls,
    detect_platform,
    parse_timecode,
    platform_of_host,
)

YT = Platform.youtube
TW = Platform.twitch
KI = Platform.kick


@pytest.mark.parametrize(
    ("url", "platform", "kind", "video_id", "start"),
    [
        # YouTube
        ("https://www.youtube.com/watch?v=dQw4w9WgXcQ", YT, LinkKind.video, "dQw4w9WgXcQ", None),
        ("youtube.com/watch?v=dQw4w9WgXcQ&t=1m30s", YT, LinkKind.video, "dQw4w9WgXcQ", 90),
        ("https://youtu.be/dQw4w9WgXcQ", YT, LinkKind.video, "dQw4w9WgXcQ", None),
        ("https://youtu.be/dQw4w9WgXcQ?t=42", YT, LinkKind.video, "dQw4w9WgXcQ", 42),
        ("https://youtu.be/dQw4w9WgXcQ?si=abc&t=1h2m3s", YT, LinkKind.video, "dQw4w9WgXcQ", 3723),
        ("https://m.youtube.com/watch?v=dQw4w9WgXcQ&list=PL1&index=2", YT, LinkKind.video, "dQw4w9WgXcQ", None),
        ("https://www.youtube.com/live/dQw4w9WgXcQ?feature=share", YT, LinkKind.video, "dQw4w9WgXcQ", None),
        ("https://youtube.com/shorts/dQw4w9WgXcQ", YT, LinkKind.video, "dQw4w9WgXcQ", None),
        ("https://www.youtube-nocookie.com/embed/dQw4w9WgXcQ?start=15", YT, LinkKind.video, "dQw4w9WgXcQ", 15),
        ("https://music.youtube.com/watch?v=dQw4w9WgXcQ", YT, LinkKind.video, "dQw4w9WgXcQ", None),
        ("https://www.youtube.com/watch?v=dQw4w9WgXcQ#t=2m", YT, LinkKind.video, "dQw4w9WgXcQ", 120),
        # Twitch
        ("https://www.twitch.tv/videos/2245678901", TW, LinkKind.vod, "2245678901", None),
        ("twitch.tv/videos/2245678901?t=01h02m03s", TW, LinkKind.vod, "2245678901", 3723),
        ("https://m.twitch.tv/videos/2245678901?t=5m", TW, LinkKind.vod, "2245678901", 300),
        ("https://www.twitch.tv/somechannel/video/2245678901", TW, LinkKind.vod, "2245678901", None),
        ("https://player.twitch.tv/?video=v2245678901&parent=x.com", TW, LinkKind.vod, "2245678901", None),
        ("https://clips.twitch.tv/FunnyClipSlug-abc123", TW, LinkKind.clip, "FunnyClipSlug-abc123", None),
        ("https://www.twitch.tv/somechannel/clip/FunnyClipSlug-abc123", TW, LinkKind.clip, "FunnyClipSlug-abc123", None),
        ("https://www.twitch.tv/SomeChannel", TW, LinkKind.channel, "somechannel", None),
        ("https://www.twitch.tv/SomeChannel/videos?filter=archives", TW, LinkKind.channel, "somechannel", None),
        ("https://player.twitch.tv/?channel=SomeChannel", TW, LinkKind.live, "somechannel", None),
        # Kick
        ("https://kick.com/video/0b4f4f0e-1c2d-4e5f-8a9b-123456789abc", KI, LinkKind.vod,
         "0b4f4f0e-1c2d-4e5f-8a9b-123456789abc", None),
        ("https://kick.com/streamer/videos/0b4f4f0e-1c2d-4e5f-8a9b-123456789abc?t=90", KI, LinkKind.vod,
         "0b4f4f0e-1c2d-4e5f-8a9b-123456789abc", 90),
        ("https://kick.com/streamer/clips/clip_01HABCDEF", KI, LinkKind.clip, "clip_01HABCDEF", None),
        ("https://kick.com/streamer?clip=clip_01HABCDEF", KI, LinkKind.clip, "clip_01HABCDEF", None),
        ("https://www.kick.com/streamer", KI, LinkKind.channel, "streamer", None),
        ("https://kick.com/Streamer/videos", KI, LinkKind.channel, "streamer", None),
        # YouTube channels
        ("https://www.youtube.com/@SomeStreamer", YT, LinkKind.channel, "@SomeStreamer", None),
        ("https://www.youtube.com/@SomeStreamer/streams", YT, LinkKind.channel, "@SomeStreamer", None),
        ("https://youtube.com/channel/UC1234567890abcdefghij", YT, LinkKind.channel, "channel/UC1234567890abcdefghij", None),
        ("https://www.youtube.com/c/SomeName/videos", YT, LinkKind.channel, "c/SomeName", None),
    ],
)
def test_detect_platform(url, platform, kind, video_id, start):
    match = detect_platform(url)
    assert match is not None, url
    assert (match.platform, match.kind, match.video_id) == (platform, kind, video_id)
    assert match.start_s == start


@pytest.mark.parametrize(
    "url",
    [
        "",
        "not a url",
        "ftp://youtube.com/watch?v=dQw4w9WgXcQ",
        "https://example.com/video.mp4",
        "https://www.youtube.com/watch?v=short",
        "https://www.youtube.com/@",
        "https://www.youtube.com/feed/subscriptions",
        "https://www.twitch.tv/directory",
        "https://www.twitch.tv/videos/notanumber",
        "https://vimeo.com/123456",
    ],
)
def test_rejects_unrecognized_links(url):
    assert detect_platform(url) is None


def test_platform_of_host_for_chip_highlight():
    assert platform_of_host("https://www.youtube.com/@channel") == Platform.youtube
    assert platform_of_host("https://clips.twitch.tv/x") == Platform.twitch
    assert platform_of_host("kick.com") == Platform.kick
    assert platform_of_host("https://vimeo.com/1") is None


@pytest.mark.parametrize(
    ("value", "seconds"),
    [("90", 90), ("90s", 90), ("2m", 120), ("1h2m3s", 3723), ("01h02m03s", 3723), ("1:02:03", 3723), ("", None), ("abc", None)],
)
def test_parse_timecode(value, seconds):
    assert parse_timecode(value) == seconds


def test_channel_listing_urls():
    assert channel_listing_urls(detect_platform("twitch.tv/Foo")) == [
        "https://www.twitch.tv/foo/videos?filter=archives&sort=time"
    ]
    assert channel_listing_urls(detect_platform("kick.com/foo")) == ["https://kick.com/foo/videos"]
    assert channel_listing_urls(detect_platform("youtube.com/@Foo/videos")) == [
        "https://www.youtube.com/@Foo/streams",
        "https://www.youtube.com/@Foo/videos",
    ]