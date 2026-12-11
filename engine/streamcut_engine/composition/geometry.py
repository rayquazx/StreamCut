"""The one place where composition geometry is computed (preview, editor proxy and export use it).

All sizes are in pixels of the *output* frame (e.g. 1080x1920) and of the *decoded* source frame
(ffmpeg auto-rotates, so a phone video stored 1920x1080 with rotation 90 decodes as 1080x1920).
Anamorphic sources (SAR != 1) are handled by doing the aspect math in display pixels and cropping in
storage pixels: one crop + one scale, no extra resampling pass. Every size/offset is even (yuv420p).

Order in the filter graph for every source view: crop (storage px) -> scale (lanczos) -> setsar=1.
"""

from __future__ import annotations

import json
import math
import subprocess
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

from ..media.tools import NO_WINDOW, require_tool
from ..schemas import ClipComposition, CropMode, CropTrack, FillMode, LayoutKind, RelRect

SCALE_FLAGS = "lanczos+accurate_rnd+full_chroma_int"
UPSCALE_WARN = 1.3  # «quality is lower»: more than 1.3 output px per source px
MAX_ZOOM = 3.0


def even(v: float) -> int:
    """Nearest even integer, halves rounded up (607.5 -> 608, 405 -> 406; Python's round() would go to 404)."""
    return max(2, int(math.floor(v / 2 + 0.5)) * 2)


def even_floor(v: float) -> int:
    return max(0, int(v // 2) * 2)


# --- source --------------------------------------------------------------------------


@dataclass(frozen=True)
class SourceGeom:
    """The source as the filter graph sees it: decoded (auto-rotated) size and pixel aspect."""

    width: int
    height: int
    sar: float = 1.0
    rotation: int = 0

    @property
    def display_w(self) -> float:
        return self.width * self.sar

    @property
    def display_h(self) -> float:
        return float(self.height)

    @property
    def display_size(self) -> tuple[int, int]:
        return even(self.display_w), even(self.display_h)


def parse_probe_stream(stream: dict) -> SourceGeom:
    """SourceGeom from an ffprobe video stream (width/height, sample_aspect_ratio, rotation)."""
    w, h = int(stream.get("width") or 1920), int(stream.get("height") or 1080)
    sar = 1.0
    raw = str(stream.get("sample_aspect_ratio") or "1:1")
    if ":" in raw:
        num, den = raw.split(":", 1)
        try:
            if int(num) > 0 and int(den) > 0:
                sar = int(num) / int(den)
        except ValueError:
            pass
    rotation = 0
    for sd in stream.get("side_data_list") or []:
        if "rotation" in sd:
            rotation = int(float(sd["rotation"]))
    if not rotation and (stream.get("tags") or {}).get("rotate"):
        rotation = int(float(stream["tags"]["rotate"]))
    if abs(rotation) % 180 == 90:  # auto-rotation transposes the frame: size and SAR swap
        w, h, sar = h, w, 1 / sar
    return SourceGeom(w, h, round(sar, 6), rotation % 360)


@lru_cache(maxsize=64)
def _probe_cached(path: str, mtime: float, size: int) -> SourceGeom:
    out = subprocess.run(
        [require_tool("ffprobe"), "-v", "error", "-select_streams", "v:0", "-show_entries",
         "stream=width,height,sample_aspect_ratio:stream_side_data=rotation:stream_tags=rotate", "-of", "json", path],
        capture_output=True, text=True, encoding="utf-8", errors="replace", creationflags=NO_WINDOW, timeout=60,
    ).stdout
    streams = (json.loads(out or "{}").get("streams") or [{}])
    return parse_probe_stream(streams[0] if streams else {})


def probe_source(path: Path) -> SourceGeom:
    st = path.stat()
    return _probe_cached(str(path), st.st_mtime, st.st_size)


# --- windows (source regions) ----------------------------------------------------------


@dataclass(frozen=True)
class Window:
    """A source region (storage px), possibly moving over time: (t, left) / (t, top) points."""

    w: int
    h: int
    xs: tuple[tuple[float, float], ...]
    ys: tuple[tuple[float, float], ...]

    def at(self, t: float) -> tuple[float, float]:
        return _interp(self.xs, t), _interp(self.ys, t)


def _interp(points: tuple[tuple[float, float], ...], t: float) -> float:
    if t <= points[0][0]:
        return points[0][1]
    for (t0, v0), (t1, v1) in zip(points, points[1:]):
        if t <= t1:
            return v0 + (v1 - v0) * (t - t0) / max(t1 - t0, 1e-6)
    return points[-1][1]


def window_size(src: SourceGeom, aspect: float, zoom: float = 1.0) -> tuple[int, int]:
    """Largest source region with display aspect `aspect` (w/h), shrunk by `zoom` (storage px, even)."""
    zoom = min(max(zoom, 1.0), MAX_ZOOM)
    dw, dh = src.display_w, src.display_h
    if dw / dh > aspect:
        h_d = dh / zoom
        w_d = h_d * aspect
    else:
        w_d = dw / zoom
        h_d = w_d / aspect
    w = min(even(w_d / src.sar), src.width - src.width % 2)
    h = min(even(h_d), src.height - src.height % 2)
    return w, h


def place(src: SourceGeom, w: int, h: int, centres: list[tuple[float, float, float]]) -> Window:
    """Window of w x h whose centre follows (t, cx, cy) in relative coords, clamped inside the frame."""
    def clamp(v: float, size: int, total: int) -> float:
        return min(max(v, 0.0), float(total - size))

    xs = [(t, clamp(cx * src.width - w / 2, w, src.width)) for t, cx, _ in centres]
    ys = [(t, clamp(cy * src.height - h / 2, h, src.height)) for t, _, cy in centres]
    if len(xs) == 1:  # static: even offsets
        xs = [(xs[0][0], float(even_floor(xs[0][1])))]
        ys = [(ys[0][0], float(even_floor(ys[0][1])))]
    return Window(w, h, tuple(xs), tuple(ys))


def region_window(src: SourceGeom, region: RelRect, aspect: float) -> Window:
    """A relative region (webcam) widened around its centre to the target display aspect, inside the frame."""
    cx, cy = region.x + region.w / 2, region.y + region.h / 2
    w_d, h_d = region.w * src.display_w, region.h * src.display_h
    if w_d / h_d > aspect:
        h_d = w_d / aspect
    else:
        w_d = h_d * aspect
    fit = min(1.0, src.display_w / w_d, src.display_h / h_d)
    w = min(even(w_d * fit / src.sar), src.width - src.width % 2)
    h = min(even(h_d * fit), src.height - src.height % 2)
    return place(src, w, h, [(0.0, cx, cy)])


# --- views and the whole layout ----------------------------------------------------------


@dataclass(frozen=True)
class Box:
    x: int
    y: int
    w: int
    h: int


@dataclass(frozen=True)
class View:
    """One source region drawn into a box of the output frame.

    crop: `window` scaled to fill `box` exactly.
    fit:  `window` scaled to `fg` (inside `box`), the rest of `box` is background.
    """

    kind: str  # crop | fit
    box: Box
    fg: Box  # where the window lands (absolute output px)
    window: Window
    upscale: float  # output px per source display px
    sharpen: bool = False

    @property
    def needs_background(self) -> bool:
        return self.kind == "fit" and (self.fg.w < self.box.w or self.fg.h < self.box.h)


@dataclass(frozen=True)
class PipStyle:
    border: int  # px, 0 = none
    radius: int  # px, 0 = square corners


@dataclass
class Plan:
    width: int
    height: int
    main: View
    face: View | None = None  # split: the webcam half; pip: the small window
    face_from_file: bool = False  # the second view comes from another video file (cover-scaled)
    pip: PipStyle | None = None
    notices: list[tuple[str, dict]] = field(default_factory=list)


def crop_view(src: SourceGeom, box: Box, centres: list[tuple[float, float, float]], zoom: float, sharpen: bool) -> View:
    w, h = window_size(src, box.w / box.h, zoom)
    win = place(src, w, h, centres)
    upscale = box.h / h  # display height == storage height
    return View("crop", box, box, win, round(upscale, 3), sharpen and upscale > 1.05)


def fit_view(src: SourceGeom, box: Box, zoom: float, y_pos: float) -> View:
    """The whole source inside the box (zoom > 1 enlarges it and cuts the edges), vertical position y_pos 0..1."""
    zoom = min(max(zoom, 1.0), 1.5)
    s = min(box.w / src.display_w, box.h / src.display_h) * zoom
    vis_w, vis_h = min(src.display_w * s, box.w), min(src.display_h * s, box.h)
    fg_w, fg_h = min(even(vis_w), box.w), min(even(vis_h), box.h)
    w = min(even(fg_w / s / src.sar), src.width - src.width % 2)
    h = min(even(fg_h / s), src.height - src.height % 2)
    win = place(src, w, h, [(0.0, 0.5, 0.5)])
    fx = box.x + even_floor((box.w - fg_w) / 2)
    fy = box.y + even_floor((box.h - fg_h) * min(max(y_pos, 0.0), 1.0))
    return View("fit", box, Box(fx, fy, fg_w, fg_h), win, round(fg_h / h, 3))


def fit_overlays(main: View, out_h: int, safe_top: int, safe_bottom: int, sub_h: float, hook_min_h: float,
                 gap: float = 12.0) -> tuple[float, float, float] | None:
    """Fit: where the subtitles and the hook title go in the background bands around the video, inside
    the platform safe area [safe_top, out_h - safe_bottom]. Returns (subtitles top y, hook top y, hook
    height) in px. The subtitles are centred in the band under the video; the hook gets the whole band
    above it (the ASS shrinks a long title to fit). A band too small presses the overlay to the safe
    edge (better to touch the video than to go under the platform UI).
    None when there are no bands (the video fills the height)."""
    if main.kind != "fit" or main.fg.h >= main.box.h:
        return None
    top, bottom = safe_top, out_h - safe_bottom
    video_top, video_bottom = main.fg.y, main.fg.y + main.fg.h
    lo, hi = max(video_bottom, top), bottom
    sub_y = lo + (hi - lo - sub_h) / 2 if hi - lo >= sub_h else max(top, hi - sub_h)
    band = min(video_top - gap, bottom) - top
    return sub_y, top, max(band, hook_min_h)


def main_centres(clip: ClipComposition, track: CropTrack | None, follow_face: bool) -> list[tuple[float, float, float]]:
    if clip.crop_mode == CropMode.manual:
        return [(0.0, clip.manual_x, clip.manual_y)]
    if clip.crop_mode == CropMode.face and follow_face and track is not None and track.source == "face" and track.points:
        return [(p.t, p.cx, p.cy) for p in track.points]
    return [(0.0, 0.5, 0.5)]


def source_view(src: SourceGeom, box: Box, clip: ClipComposition, track: CropTrack | None, follow_face: bool) -> View:
    if clip.fill == FillMode.fit:
        return fit_view(src, box, clip.fit_zoom, clip.fit_y)
    zoom = clip.zoom if clip.crop_mode == CropMode.manual else 1.0
    return crop_view(src, box, main_centres(clip, track, follow_face), zoom, clip.sharpen)


def facecam_region(clip: ClipComposition, track: CropTrack | None) -> RelRect | None:
    if clip.second.region is not None:
        return clip.second.region
    return track.facecam if track else None


def plan(src: SourceGeom, out_w: int, out_h: int, layout: LayoutKind, clip: ClipComposition,
         track: CropTrack | None) -> Plan:
    W, H = even(out_w), even(out_h)
    notices: list[tuple[str, dict]] = []
    from_file = clip.second.kind == "file"
    region = None if from_file else facecam_region(clip, track)
    if layout in (LayoutKind.split, LayoutKind.pip) and not from_file and region is None:
        notices.append(("no_facecam", {}))

    if layout == LayoutKind.split:
        top_h = even(H * clip.split.ratio)
        top, bottom = Box(0, 0, W, top_h), Box(0, top_h, W, H - top_h)
        face_box, main_box = (top, bottom) if clip.split.face_on_top else (bottom, top)
        main = source_view(src, main_box, clip, track, follow_face=False)  # the face has its own half
        face = _face_view(src, face_box, region, clip)
        result = Plan(W, H, main, face, from_file, notices=notices)
    elif layout == LayoutKind.pip:
        main = source_view(src, Box(0, 0, W, H), clip, track, follow_face=False)
        aspect = (region.w * src.display_w) / (region.h * src.display_h) if region else 16 / 9
        pw = even(W * clip.pip.size / 100)
        ph = min(even(pw / aspect), even(H / 2))
        m = even(W * clip.pip.margin / 100)
        corner = clip.pip.corner
        px = m if corner in ("tl", "bl") else W - pw - m
        py = m if corner in ("tl", "tr") else H - ph - m
        face = _face_view(src, Box(px, py, pw, ph), region, clip)
        style = PipStyle(border=even(pw * 0.012) if clip.pip.border else 0, radius=even(pw * 0.06) if clip.pip.rounded else 0)
        result = Plan(W, H, main, face, from_file, style, notices)
    else:
        result = Plan(W, H, source_view(src, Box(0, 0, W, H), clip, track, follow_face=True), notices=notices)

    m = result.main
    if m.kind == "crop" and m.upscale > UPSCALE_WARN:
        notices.append(("upscale", {"factor": round(m.upscale, 2), "source_height": src.height, "crop_height": m.window.h}))
    return result


def _face_view(src: SourceGeom, box: Box, region: RelRect | None, clip: ClipComposition) -> View:
    if region is None:  # no face found and nothing chosen: centre crop (the UI asks to pick it manually)
        w, h = window_size(src, box.w / box.h)
        win = place(src, w, h, [(0.0, 0.5, 0.5)])
    else:
        win = region_window(src, region, box.w / box.h)
    return View("crop", box, box, win, round(box.h / win.h, 3))
