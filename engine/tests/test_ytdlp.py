"""yt-dlp glue without network: quality list, size estimates, error mapping."""

import pytest

from streamcut_engine.source.ytdlp import build_qualities, map_ytdlp_error


def _fmt(fid, height=None, fps=None, vcodec="avc1.640028", acodec="none", **kw):
    return {"format_id": fid, "height": height, "fps": fps, "vcodec": vcodec, "acodec": acodec, **kw}


YOUTUBE_INFO = {
    "duration": 600,
    "formats": [
        _fmt("sb0", 90, vcodec="none", protocol="mhtml"),
        _fmt("140", vcodec="none", acodec="mp4a.40.2", ext="m4a", abr=128, filesize=10_000_000),
        _fmt("251", vcodec="none", acodec="opus", ext="webm", abr=160, filesize=12_000_000),
        _fmt("18", 360, 30, acodec="mp4a.40.2", filesize=30_000_000),
        _fmt("136", 720, 30, filesize=100_000_000),
        _fmt("298", 720, 60, filesize=150_000_000),
        _fmt("299", 1080, 60, filesize=300_000_000),
        _fmt("303", 1080, 60, vcodec="vp9", filesize=250_000_000, tbr=9999),
        _fmt("137", 1080, 30, filesize_approx=200_000_000),
        _fmt("160", 144, 30, filesize=1_000_000),
    ],
}


def test_youtube_qualities_sorted_with_audio_size():
    qualities = build_qualities(YOUTUBE_INFO)
    assert [q.label for q in qualities] == ["1080p60", "1080p", "720p60", "720p", "360p"]
    top = qualities[0]
    assert top.id.startswith("299+140")  # prefers H.264 over VP9, m4a audio for mp4 merge
    assert top.size_bytes == 310_000_000
    assert not top.size_is_approx
    assert qualities[1].size_is_approx  # filesize_approx
    assert qualities[-1].id.startswith("18/")  # muxed format, no separate audio
    assert qualities[-1].size_bytes == 30_000_000


def test_twitch_hls_size_from_bitrate():
    info = {
        "duration": 3600,
        "formats": [
            _fmt("Audio_Only", vcodec="none", acodec="mp4a", tbr=160),
            _fmt("480p30", 480, 30, acodec="mp4a", tbr=1500),
            _fmt("1080p60", 1080, 60, acodec="mp4a", tbr=6000),
        ],
    }
    q = build_qualities(info)
    assert [x.label for x in q] == ["1080p60", "480p"]
    assert q[0].size_bytes == 6000 * 1000 // 8 * 3600
    assert q[0].size_is_approx


class FakeDownloadError(Exception):
    pass


@pytest.mark.parametrize(
    ("message", "code"),
    [
        ("ERROR: [youtube] abc: Private video. Sign in if you've been granted access", "vod_private"),
        ("ERROR: [twitch:vod] 123: This video is only available for subscribers", "vod_subscribers_only"),
        ("ERROR: [youtube] abc: Join this channel to get access to members-only content", "vod_subscribers_only"),
        ("ERROR: [youtube] abc: Video unavailable. This video has been removed by the uploader", "vod_not_found"),
        ("ERROR: [twitch:vod] 1: Video 1 does not exist", "vod_not_found"),
        ("ERROR: Unable to download webpage: <urlopen error [Errno 11001] getaddrinfo failed>", "no_internet"),
        ("ERROR: Unsupported URL: https://example.com", "invalid_url"),
        ("ERROR: [youtube] abc: Sign in to confirm your age", "vod_age_restricted"),
        ("ERROR: [youtube] abc: Sign in to confirm you’re not a bot", "ytdlp_blocked"),
        ("ERROR: [youtube] abc: Requested format is not available", "quality_unavailable"),
        ("ERROR: something new and weird", "ytdlp_failed"),
    ],
)
def test_error_mapping(message, code):
    err = map_ytdlp_error(FakeDownloadError(message))
    assert err.code == code
    assert not err.message.startswith("ERROR:")
