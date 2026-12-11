"""yt-dlp as a library: metadata probe and resumable download.

All functions are blocking: call them via run_in_thread. The pinned version
lives in pyproject.toml; `POST /tools/ytdlp/update` upgrades it in place
(platforms break downloaders often).
"""

from __future__ import annotations

import contextlib
import contextvars
import logging
import os
import threading
import time
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import psutil

from ..config import FALLBACK_BITRATE_BPS
from ..errors import EngineError
from ..resources import governor, kill_tree
from ..schemas import LinkInfo, QualityOption, TaskTransfer
from .platforms import PlatformMatch

try:  # imported lazily so the engine still starts (and reports) without it
    import yt_dlp
    from yt_dlp.utils import DownloadCancelled
except ImportError:  # pragma: no cover
    yt_dlp = None  # type: ignore[assignment]
    DownloadCancelled = Exception  # type: ignore[assignment,misc]

log = logging.getLogger(__name__)

MAX_QUALITIES = 6
# Input options for the ffmpeg yt-dlp runs on a URL (clip pieces via download_ranges): reconnect on
# dropped HTTP connections, and fail after 30 s without data instead of waiting forever.
FFMPEG_URL_INPUT_ARGS = ["-reconnect", "1", "-reconnect_streamed", "1", "-reconnect_delay_max", "5",
                         "-rw_timeout", "30000000"]
MIN_HEIGHT = 360


def ytdlp_version() -> str | None:
    return yt_dlp.version.__version__ if yt_dlp else None


def _require() -> Any:
    if yt_dlp is None:
        raise EngineError("ytdlp_missing", "yt-dlp is not installed (npm run setup)", 503)
    return yt_dlp


class _Logger:
    def debug(self, msg: str) -> None:
        if not msg.startswith("[download]"):
            log.debug(msg)

    def info(self, msg: str) -> None:
        log.debug(msg)

    def warning(self, msg: str) -> None:
        log.warning("yt-dlp: %s", msg)

    def error(self, msg: str) -> None:
        log.error("yt-dlp: %s", msg)


class _UserCancelled(DownloadCancelled):  # type: ignore[misc,valid-type]
    msg = "Cancelled by user"


def _base_opts() -> dict[str, Any]:
    from ..media.tools import find_tool

    ffmpeg_path = find_tool("ffmpeg")
    return {
        **({"ffmpeg_location": ffmpeg_path} if ffmpeg_path else {}),
        "quiet": True,
        "no_warnings": False,
        "noprogress": True,
        "noplaylist": True,
        "logger": _Logger(),
        "socket_timeout": 20,
        # YouTube needs a JS runtime for signatures; use whichever is installed.
        "js_runtimes": {"deno": {}, "node": {}},
    }


# --- errors -------------------------------------------------------------------

_ERROR_RULES: list[tuple[str, tuple[str, ...]]] = [
    ("quality_unavailable", ("requested format is not available",)),
    ("vod_subscribers_only", ("subscriber", "sub-only", "members-only", "join this channel", "members only")),
    ("vod_private", ("private video", "video is private", "this video is private", "is private")),
    ("vod_age_restricted", ("confirm your age", "age-restricted", "age restricted")),
    ("ytdlp_blocked", ("not a bot", "http error 403", "precondition", "cloudflare")),
    ("vod_not_found", (
        "video unavailable", "has been removed", "does not exist", "not available",
        "http error 404", "404: not found", "no longer available", "deleted", "unavailable",
    )),
    ("no_internet", (
        "getaddrinfo", "failed to resolve", "name or service not known", "errno 11001",
        "network is unreachable", "timed out", "connection refused", "connection reset",
        "temporary failure in name resolution", "no route to host", "urlopen error",
    )),
    ("invalid_url", ("unsupported url", "is not a valid url")),
]


def map_ytdlp_error(exc: BaseException) -> EngineError:
    """Translate a yt-dlp exception into a stable EngineError code."""
    text = str(exc)
    lowered = text.lower()
    cause = getattr(exc, "exc_info", None)
    if cause and cause[1] is not None:
        lowered += " " + str(cause[1]).lower()
        try:
            from yt_dlp.networking.exceptions import TransportError

            if isinstance(cause[1], TransportError) and "http error" not in lowered:
                return EngineError("no_internet", text, 503)
        except ImportError:  # pragma: no cover
            pass
    for code, needles in _ERROR_RULES:
        if any(n in lowered for n in needles):
            status = 503 if code == "no_internet" else 400
            return EngineError(code, text.removeprefix("ERROR: "), status)
    return EngineError("ytdlp_failed", text.removeprefix("ERROR: "), 502)


# --- probe --------------------------------------------------------------------


def _size_of(fmt: dict[str, Any] | None, duration: float | None) -> tuple[int | None, bool]:
    if not fmt:
        return None, False
    if fmt.get("filesize"):
        return int(fmt["filesize"]), False
    if fmt.get("filesize_approx"):
        return int(fmt["filesize_approx"]), True
    if fmt.get("tbr") and duration:
        return int(fmt["tbr"] * 1000 / 8 * duration), True
    return None, True


def _best_audio(formats: list[dict[str, Any]]) -> dict[str, Any] | None:
    audio = [f for f in formats if f.get("vcodec") == "none" and f.get("acodec") not in (None, "none")]
    if not audio:
        return None
    # m4a merges into mp4 without re-encoding; then highest bitrate.
    return max(audio, key=lambda f: (f.get("ext") == "m4a", f.get("abr") or f.get("tbr") or 0))


def build_qualities(info: dict[str, Any]) -> list[QualityOption]:
    formats: list[dict[str, Any]] = info.get("formats") or []
    duration = info.get("duration")
    audio = _best_audio(formats)
    best: dict[str, tuple[tuple[Any, ...], dict[str, Any]]] = {}
    for f in formats:
        height = f.get("height")
        if f.get("vcodec") in (None, "none") or not height:
            continue
        if f.get("protocol") == "mhtml":
            continue
        fps = round(f["fps"]) if f.get("fps") else None
        label = f"{height}p{fps if fps and fps >= 50 else ''}"
        vcodec = str(f.get("vcodec") or "")
        # Prefer H.264 (easy to decode/edit later), then higher bitrate.
        score = (vcodec.startswith(("avc", "h264")), f.get("tbr") or 0)
        if label not in best or score > best[label][0]:
            best[label] = (score, f)

    options: list[QualityOption] = []
    for label, (_, f) in best.items():
        has_audio = f.get("acodec") not in (None, "none")
        size, approx = _size_of(f, duration)
        height = int(f["height"])
        if has_audio or audio is None:
            selector = f"{f['format_id']}/best[height<={height}]/best"
        else:
            a_size, a_approx = _size_of(audio, duration)
            if size is not None and a_size is not None:
                size += a_size
            approx = approx or a_approx
            selector = (
                f"{f['format_id']}+{audio['format_id']}"
                f"/bv*[height<={height}]+ba/b[height<={height}]/b"
            )
        fps = round(f["fps"]) if f.get("fps") else None
        options.append(
            QualityOption(id=selector, label=label, height=height, fps=fps, size_bytes=size, size_is_approx=approx)
        )
    options.sort(key=lambda q: (q.height, q.fps or 0), reverse=True)
    # Hide tiny variants unless the video has nothing better (old uploads).
    if any(q.height >= MIN_HEIGHT for q in options):
        options = [q for q in options if q.height >= MIN_HEIGHT]
    return options[:MAX_QUALITIES]


def probe_url(url: str, match: PlatformMatch) -> LinkInfo:
    lib = _require()
    try:
        with lib.YoutubeDL({**_base_opts(), "skip_download": True}) as ydl:
            info = ydl.extract_info(url, download=False)
    except Exception as exc:  # noqa: BLE001 - yt-dlp raises many types
        raise map_ytdlp_error(exc) from exc
    if not info:
        raise EngineError("vod_not_found", "No video info", 400)
    if info.get("_type") == "playlist":
        raise EngineError("invalid_url", "Playlists are not supported, paste a single video link", 400)
    if info.get("is_live") or info.get("live_status") in ("is_live", "is_upcoming"):
        raise EngineError("live_not_supported", "Live streams are not supported, use the VOD link", 400)
    qualities = build_qualities(info)
    if not qualities:
        raise EngineError("no_formats", "No downloadable video formats", 400)
    return LinkInfo(
        url=url,
        platform=match.platform,
        kind=match.kind,
        video_id=match.video_id,  # yt-dlp prefixes Twitch ids with "v"; GQL needs the bare one
        start_s=match.start_s,
        title=info.get("title") or info.get("fulltitle") or match.video_id,
        channel=info.get("uploader") or info.get("channel") or info.get("creator"),
        duration_s=float(info["duration"]) if info.get("duration") else None,
        thumbnail_url=info.get("thumbnail"),
        published_at=published_at(info),
        category=category_of(info),
        qualities=qualities,
    )


def published_at(info: dict[str, Any]) -> float | None:
    """Epoch seconds from yt-dlp's timestamp / release_timestamp / upload_date (YYYYMMDD, UTC)."""
    for key in ("timestamp", "release_timestamp"):
        value = info.get(key)
        if isinstance(value, (int, float)) and value > 0:
            return float(value)
    date = info.get("upload_date") or info.get("release_date")
    if isinstance(date, str) and len(date) == 8 and date.isdigit():
        from datetime import datetime, timezone

        try:
            return datetime.strptime(date, "%Y%m%d").replace(tzinfo=timezone.utc).timestamp()
        except ValueError:
            return None
    return None


def category_of(info: dict[str, Any]) -> str | None:
    """The game / stream category (Twitch, Kick); YouTube's generic categories are not useful."""
    for key in ("game", "category"):
        value = info.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()[:100]
    cats = info.get("categories")
    if isinstance(cats, list) and cats and isinstance(cats[0], str):
        if cats[0] not in ("Gaming", "People & Blogs", "Entertainment"):  # YouTube's broad buckets
            return cats[0].strip()[:100]
    return None


# --- channel listing -----------------------------------------------------------


def list_channel_vods(urls: list[str], limit: int) -> tuple[str, list[dict[str, Any]]]:
    """The latest `limit` past broadcasts of a channel, newest first, without downloading or probing
    each one (flat listing). Tries the listing pages in order; returns (page read, entries).

    Entries: {url, id, title, duration, published_at, thumbnail}. A live broadcast still in progress is
    skipped: its VOD is not complete yet.
    """
    lib = _require()
    opts = {
        **_base_opts(),
        "noplaylist": False,  # the one place we want a playlist
        "extract_flat": "in_playlist",
        "playlistend": limit,
        "skip_download": True,
    }
    last_error: EngineError | None = None
    for url in urls:
        try:
            with lib.YoutubeDL(opts) as ydl:
                info = ydl.extract_info(url, download=False)
        except Exception as exc:  # noqa: BLE001
            err = map_ytdlp_error(exc)
            if err.code in ("invalid_url", "ytdlp_failed"):
                err = EngineError("channel_listing_unsupported", err.message, 400)
            last_error = err
            continue
        entries = [e for e in (info or {}).get("entries") or [] if isinstance(e, dict)]
        vods = [_flat_vod(e) for e in entries]
        vods = [v for v in vods if v is not None][:limit]
        if vods:
            return url, vods
        last_error = None  # the page exists, it is just empty: try the next one
    if last_error is not None:
        raise last_error
    return urls[-1], []


def _flat_vod(entry: dict[str, Any]) -> dict[str, Any] | None:
    if entry.get("live_status") in ("is_live", "is_upcoming") or entry.get("is_live"):
        return None
    url = entry.get("url") or entry.get("webpage_url")
    if not isinstance(url, str) or not url.startswith("http"):
        vid = entry.get("id")
        if entry.get("ie_key") == "Youtube" and isinstance(vid, str):
            url = f"https://www.youtube.com/watch?v={vid}"
        else:
            return None
    thumbs = entry.get("thumbnails") or []
    thumb = entry.get("thumbnail") or (thumbs[-1].get("url") if thumbs and isinstance(thumbs[-1], dict) else None)
    return {
        "url": url,
        "id": str(entry.get("id") or ""),
        "title": entry.get("title") or url,
        "duration": float(entry["duration"]) if entry.get("duration") else None,
        "published_at": published_at(entry),
        "thumbnail": thumb,
    }


def estimate_size(quality: QualityOption | None, duration_s: float | None) -> int | None:
    if quality and quality.size_bytes:
        return quality.size_bytes
    if duration_s:
        return int(duration_s * FALLBACK_BITRATE_BPS / 8)
    return None


# --- download -----------------------------------------------------------------


class _DownloadProgress:
    """Aggregates yt-dlp hook calls (possibly several files: video + audio)."""

    def __init__(self, expected_total: int | None, report: Callable[[float, TaskTransfer], None]) -> None:
        self.expected_total = expected_total
        self.report = report
        self.files: dict[str, tuple[int, int]] = {}
        self.last_fraction = 0.0

    def __call__(self, d: dict[str, Any]) -> None:
        name = str(d.get("filename") or d.get("tmpfilename") or "")
        downloaded = int(d.get("downloaded_bytes") or 0)
        total = int(d.get("total_bytes") or d.get("total_bytes_estimate") or 0)
        if d.get("status") == "finished":
            total = total or downloaded
            downloaded = total
        self.files[name] = (downloaded, total)
        done = sum(v[0] for v in self.files.values())
        known_total = sum(v[1] for v in self.files.values())
        total_all = max(known_total, self.expected_total or 0) or None
        fraction = min(done / total_all, 1.0) if total_all else 0.0
        self.last_fraction = max(self.last_fraction, fraction)  # never go backwards
        speed = d.get("speed")
        eta = (total_all - done) / speed if speed and total_all and total_all > done else d.get("eta")
        self.report(
            self.last_fraction,
            TaskTransfer(downloaded_bytes=done, total_bytes=total_all, speed_bps=speed, eta_s=eta),
        )


def download(
    url: str,
    quality_id: str,
    out_dir: Path,
    ffmpeg_path: str | None,
    expected_total: int | None,
    cancel: threading.Event,
    on_progress: Callable[[float, TaskTransfer | None, str], None],
) -> Path:
    """Download into out_dir/source.<ext>. Partial files are kept so a retry resumes."""
    return _download(url, quality_id, out_dir, "source", ffmpeg_path, expected_total, cancel, on_progress)


# Fast mode: the analysis needs only the audio; the moments screen a light video; clips the pieces.
AUDIO_FORMAT = "ba/bestaudio"
PREVIEW_FORMAT = "b[height<=360]/bv*[height<=360]+ba/w"


def download_audio(url: str, out_dir: Path, ffmpeg_path: str | None, expected_total: int | None,
                   cancel: threading.Event, on_progress: Callable[[float, TaskTransfer | None, str], None]) -> Path:
    """Audio-only stream -> out_dir/audio-src.<ext>. quality_unavailable when the platform has none."""
    return _download(url, AUDIO_FORMAT, out_dir, "audio-src", ffmpeg_path, expected_total, cancel, on_progress,
                     merge=False)


def download_preview(url: str, out_dir: Path, ffmpeg_path: str | None, cancel: threading.Event,
                     on_progress: Callable[[float, TaskTransfer | None, str], None]) -> Path:
    """<=360p video with sound -> out_dir/preview.mp4 (moments player and thumbnails)."""
    return _download(url, PREVIEW_FORMAT, out_dir, "preview", ffmpeg_path, None, cancel, on_progress)


def download_section(url: str, quality_id: str, out_dir: Path, stem: str, start: float, end: float,
                     ffmpeg_path: str | None, cancel: threading.Event,
                     on_progress: Callable[[float, TaskTransfer | None, str], None]) -> Path:
    """[start, end] of the source in the chosen quality -> out_dir/<stem>.mp4. The real start lands on a
    keyframe near `start`: the caller measures it (sections.find_offset)."""
    from yt_dlp.utils import download_range_func

    return _download(url, quality_id, out_dir, stem, ffmpeg_path, None, cancel, on_progress, extra={
        "download_ranges": download_range_func(None, [(start, end)]),
        "force_keyframes_at_cuts": False,
        "external_downloader_args": {"ffmpeg_i": FFMPEG_URL_INPUT_ARGS},
    })


def _norm(path: str) -> str:
    return os.path.normcase(path.replace("/", os.sep))


@contextlib.contextmanager
def _watch_ffmpeg(out_dir: Path, cancel: threading.Event) -> Iterator[None]:
    """yt-dlp runs ffmpeg itself and only waits for it (no progress hooks), so a cancel would wait
    for the whole piece. Its ffmpeg (writes into out_dir) is adopted by the governor (priority, no
    EcoQoS, visible in the UI) and its process tree is killed on cancel."""
    stop = threading.Event()
    target = _norm(str(out_dir))

    def ours() -> list[psutil.Process]:
        found = []
        try:
            children = psutil.Process().children(recursive=True)
        except psutil.Error:
            return found
        for child in children:
            try:
                if "ffmpeg" in child.name().lower() and any(target in _norm(a) for a in child.cmdline()):
                    found.append(child)
            except psutil.Error:
                continue
        return found

    def loop() -> None:
        while not stop.wait(0.5):
            for child in ours():
                if cancel.is_set():
                    kill_tree(child.pid)
                elif governor.adopt(child.pid):
                    log.info("yt-dlp ffmpeg %s: %s", child.pid, out_dir)

    # in this task's context: the adopted ffmpeg carries its label and task id
    thread = threading.Thread(target=contextvars.copy_context().run, args=(loop,), daemon=True)
    thread.start()
    try:
        yield
    finally:
        stop.set()
        thread.join(timeout=2)


def _download(
    url: str,
    fmt: str,
    out_dir: Path,
    stem: str,
    ffmpeg_path: str | None,
    expected_total: int | None,
    cancel: threading.Event,
    on_progress: Callable[[float, TaskTransfer | None, str], None],
    merge: bool = True,
    extra: dict[str, Any] | None = None,
) -> Path:
    lib = _require()
    tracker = _DownloadProgress(expected_total, lambda f, t: on_progress(f, t, "download"))

    def hook(d: dict[str, Any]) -> None:
        if cancel.is_set():
            raise _UserCancelled()
        tracker(d)

    def pp_hook(d: dict[str, Any]) -> None:
        if cancel.is_set():
            raise _UserCancelled()
        if d.get("status") == "started" and d.get("postprocessor") in ("Merger", "FFmpegMerger"):
            on_progress(tracker.last_fraction, None, "merge")

    opts = {
        **_base_opts(),
        "format": fmt,
        "paths": {"home": str(out_dir), "temp": str(out_dir)},
        "outtmpl": {"default": f"{stem}.%(ext)s"},
        **({"merge_output_format": "mp4"} if merge else {}),
        "continuedl": True,
        "concurrent_fragment_downloads": 4,
        "retries": 10,
        "fragment_retries": 10,
        "progress_hooks": [hook],
        "postprocessor_hooks": [pp_hook],
        **(extra or {}),
    }
    if ffmpeg_path:
        opts["ffmpeg_location"] = ffmpeg_path
    started = time.monotonic()
    try:
        with _watch_ffmpeg(out_dir, cancel), lib.YoutubeDL(opts) as ydl:
            info = ydl.extract_info(url, download=True)
    except DownloadCancelled:
        raise
    except Exception as exc:  # noqa: BLE001
        if cancel.is_set():
            raise _UserCancelled() from exc
        raise map_ytdlp_error(exc) from exc
    downloads = (info or {}).get("requested_downloads") or []
    path = Path(downloads[0]["filepath"]) if downloads and downloads[0].get("filepath") else None
    if path is None or not path.is_file():
        found = sorted(p for p in out_dir.glob(f"{stem}.*") if p.suffix not in (".part", ".ytdl"))
        path = found[0] if found else None
    if path is None:
        raise EngineError("ytdlp_failed", "Download finished but the file is missing", 500)
    # Estimated sizes are often off: report a clean 100 % once the file exists.
    size = path.stat().st_size
    on_progress(1.0, TaskTransfer(downloaded_bytes=size, total_bytes=size), "download")
    log.info("downloaded %s in %.1fs -> %s", url, time.monotonic() - started, path)
    return path
