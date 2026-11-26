"""Layout geometry and the ffmpeg filter graph (crop / scale / overlay / stack).

One builder serves both the single-frame preview and the clip render, so the
preview shows exactly what the render produces (subtitles come in stage 5).
"""

from __future__ import annotations

import subprocess
import threading
from dataclasses import dataclass, field
from pathlib import Path

from ..errors import EngineError
from ..media.ffmpeg import _run_ffmpeg
from ..media.tools import NO_WINDOW, require_tool
from ..schemas import ClipComposition, CropPoint, CropTrack, FillMode, LayoutKind, OverlayBox, RelRect


# Bump when the filter graph changes: cached preview frames are keyed by it.
GRAPH_VERSION = 2


def even(v: float) -> int:
    return max(2, int(round(v / 2)) * 2)


@dataclass
class BackgroundInput:
    kind: str  # blur | color | image | video
    path: Path | None = None
    color: str = "0x0b0b0f"


@dataclass
class RenderSpec:
    video: Path
    start: float
    end: float
    src_w: int
    src_h: int
    out_w: int
    out_h: int
    layout: LayoutKind
    clip: ClipComposition
    track: CropTrack | None = None
    background: BackgroundInput = field(default_factory=lambda: BackgroundInput("blur"))
    banner: Path | None = None
    banner_box: OverlayBox | None = None
    second_video: Path | None = None

    @property
    def duration(self) -> float:
        return max(0.1, self.end - self.start)


# --- geometry -----------------------------------------------------------------


def crop_size(src_w: int, src_h: int, aspect: float) -> tuple[int, int]:
    """Largest crop of the source with the given aspect (w / h)."""
    if src_w / src_h > aspect:
        return even(src_h * aspect), even(src_h)
    return even(src_w), even(src_w / aspect)


def _lerp_expr(points: list[tuple[float, float]], offset: float) -> str:
    """Piecewise-linear function of the frame time as an ffmpeg expression."""
    tv = f"(t+{offset:.3f})" if offset else "t"
    if len(points) == 1:
        return f"{points[0][1]:.2f}"
    expr = f"{points[-1][1]:.2f}"
    for (t0, v0), (t1, v1) in reversed(list(zip(points, points[1:]))):
        slope = (v1 - v0) / max(t1 - t0, 1e-6)
        expr = f"if(lt({tv},{t1:.3f}),{v0:.2f}+{slope:.4f}*({tv}-{t0:.3f}),{expr})"
    return f"if(lt({tv},{points[0][0]:.3f}),{points[0][1]:.2f},{expr})"


def crop_edges(spec: RenderSpec, cw: int, ch: int) -> tuple[list[tuple[float, float]], list[tuple[float, float]]]:
    """Left/top edge of the crop window over time (t, px), centred on the face track and clamped."""
    pts: list[CropPoint]
    mode = spec.clip.crop_mode.value
    if mode == "face" and spec.track is not None and spec.track.source == "face":
        pts = spec.track.points
    elif mode == "manual":
        pts = [CropPoint(t=0, cx=spec.clip.manual_x, cy=0.5)]
    else:
        pts = [CropPoint(t=0, cx=0.5, cy=0.5)]
    xs = [(p.t, min(max(p.cx * spec.src_w - cw / 2, 0.0), float(spec.src_w - cw))) for p in pts]
    ys = [(p.t, min(max(p.cy * spec.src_h - ch / 2, 0.0), float(spec.src_h - ch))) for p in pts]
    return xs, ys


def crop_position(spec: RenderSpec, cw: int, ch: int, offset: float) -> tuple[str, str]:
    """x/y ffmpeg expressions for a crop window following the face track (or centre / manual)."""
    xs, ys = crop_edges(spec, cw, ch)
    x = _lerp_expr(xs, offset) if spec.src_w > cw else "0"
    y = _lerp_expr(ys, offset) if spec.src_h > ch else "0"
    return x, y


def region_px(region: RelRect, src_w: int, src_h: int, aspect: float) -> tuple[int, int, int, int]:
    """Expand a relative region around its centre to the target aspect, inside the frame."""
    cx, cy = (region.x + region.w / 2) * src_w, (region.y + region.h / 2) * src_h
    w, h = region.w * src_w, region.h * src_h
    if w / h > aspect:
        h = w / aspect
    else:
        w = h * aspect
    scale = min(1.0, src_w / w, src_h / h)
    w, h = even(w * scale), even(h * scale)
    x = int(min(max(cx - w / 2, 0), src_w - w))
    y = int(min(max(cy - h / 2, 0), src_h - h))
    return w, h, x, y


def facecam_region(spec: RenderSpec) -> RelRect | None:
    if spec.clip.second.region is not None:
        return spec.clip.second.region
    return spec.track.facecam if spec.track else None


def overlay_px(box: OverlayBox, out_w: int, out_h: int) -> tuple[int, int, int]:
    """(x, y, width) in output pixels from % coordinates."""
    return int(round(box.x / 100 * out_w)), int(round(box.y / 100 * out_h)), even(box.w / 100 * out_w)


# --- filter graph --------------------------------------------------------------


def build_graph(spec: RenderSpec, offset: float = 0.0, with_banner: bool = True) -> tuple[list[str], str]:
    """Returns (extra input args, filter_complex) producing [out] of out_w x out_h."""
    W, H = even(spec.out_w), even(spec.out_h)
    inputs: list[str] = []
    parts: list[str] = []
    next_input = 1

    def add_input(args: list[str]) -> int:
        nonlocal next_input
        inputs.extend(args)
        next_input += 1
        return next_input - 1

    def background(w: int, h: int, label: str, src: str) -> None:
        bg = spec.background
        if bg.kind == "color":
            parts.append(f"color=c={bg.color}:s={w}x{h}:r=30[{label}]")
        elif bg.kind in ("image", "video") and bg.path is not None:
            idx = add_input(["-loop", "1", "-i", str(bg.path)] if bg.kind == "image" else ["-stream_loop", "-1", "-i", str(bg.path)])
            parts.append(f"[{idx}:v]scale={w}:{h}:force_original_aspect_ratio=increase,crop={w}:{h},setsar=1[{label}]")
        else:  # blurred copy of the clip itself
            parts.append(f"[{src}]scale={w}:{h}:force_original_aspect_ratio=increase,crop={w}:{h},boxblur=20:2,setsar=1[{label}]")

    def main_view(src: str, w: int, h: int, label: str, follow: bool = True) -> None:
        """The source shaped to w x h: crop (following the face) or fit on a background."""
        if spec.clip.fill == FillMode.fit:
            fg_src = src
            if spec.background.kind == "blur" or spec.background.path is None and spec.background.kind != "color":
                # the blurred background needs its own copy of the clip
                parts.append(f"[{src}]split=2[{label}_a][{label}_b]")
                background(w, h, f"{label}_bg", f"{label}_b")
                fg_src = f"{label}_a"
            else:
                background(w, h, f"{label}_bg", src)
            parts.append(f"[{fg_src}]scale={w}:{h}:force_original_aspect_ratio=decrease,setsar=1[{label}_fg]")
            parts.append(f"[{label}_bg][{label}_fg]overlay=(W-w)/2:(H-h)/2:shortest=1[{label}]")
            return
        cw, ch = crop_size(spec.src_w, spec.src_h, w / h)
        if follow:
            x, y = crop_position(spec, cw, ch, offset)
        else:
            x, y = str((spec.src_w - cw) // 2), str((spec.src_h - ch) // 2)
        parts.append(f"[{src}]crop={cw}:{ch}:x='{x}':y='{y}',scale={w}:{h},setsar=1[{label}]")

    def second_view(src: str, w: int, h: int, label: str) -> None:
        if spec.clip.second.kind == "file" and spec.second_video is not None:
            idx = add_input(["-stream_loop", "-1", "-i", str(spec.second_video)])
            parts.append(f"[{idx}:v]scale={w}:{h}:force_original_aspect_ratio=increase,crop={w}:{h},setsar=1[{label}]")
            return
        region = facecam_region(spec)
        if region is None:  # no face found: centre crop as a safe fallback
            cw, ch = crop_size(spec.src_w, spec.src_h, w / h)
            parts.append(f"[{src}]crop={cw}:{ch},scale={w}:{h},setsar=1[{label}]")
            return
        rw, rh, rx, ry = region_px(region, spec.src_w, spec.src_h, w / h)
        parts.append(f"[{src}]crop={rw}:{rh}:{rx}:{ry},scale={w}:{h},setsar=1[{label}]")

    if spec.layout == LayoutKind.split:
        top_h = even(H * spec.clip.split.ratio)
        bot_h = H - top_h
        parts.append("[0:v]split=2[s_main][s_face]")
        face_top = spec.clip.split.face_on_top
        main_h, face_h = (bot_h, top_h) if face_top else (top_h, bot_h)
        main_view("s_main", W, main_h, "m", follow=False)  # gameplay: centred
        second_view("s_face", W, face_h, "f")
        parts.append("[f][m]vstack=inputs=2[base]" if face_top else "[m][f]vstack=inputs=2[base]")
    elif spec.layout == LayoutKind.pip:
        parts.append("[0:v]split=2[p_main][p_face]")
        main_view("p_main", W, H, "m", follow=False)  # the face is already in the window: show the game
        region = facecam_region(spec)
        aspect = (region.w * spec.src_w) / (region.h * spec.src_h) if region else 16 / 9
        pw = even(W * spec.clip.pip.size / 100)
        ph = even(pw / aspect)
        second_view("p_face", pw, ph, "f")
        m = int(W * spec.clip.pip.margin / 100)
        corner = spec.clip.pip.corner
        px = m if corner in ("tl", "bl") else W - pw - m
        py = m if corner in ("tl", "tr") else H - ph - m
        parts.append(f"[m][f]overlay={px}:{py}[base]")
    else:
        main_view("0:v", W, H, "base")

    last = "base"
    if with_banner and spec.banner is not None and spec.banner_box is not None and spec.banner_box.enabled:
        idx = add_input(["-i", str(spec.banner)])
        bx, by, bw = overlay_px(spec.banner_box, W, H)
        parts.append(f"[{idx}:v]scale={bw}:-1,format=rgba[bn]")
        parts.append(f"[{last}][bn]overlay={bx}:{by}:format=auto[withbn]")
        last = "withbn"
    parts.append(f"[{last}]format=yuv420p[out]")
    return inputs, ";".join(parts)


def render_preview(spec: RenderSpec, at: float, dst: Path, cancel: threading.Event, with_banner: bool = False) -> Path:
    """One composed frame at `at` seconds into the clip (JPEG)."""
    at = min(max(at, 0.0), spec.duration - 0.05)
    extra, graph = build_graph(spec, offset=at, with_banner=with_banner)
    dst.parent.mkdir(parents=True, exist_ok=True)
    _run_ffmpeg(
        ["-ss", f"{spec.start + at:.3f}", "-i", str(spec.video), *extra, "-filter_complex", graph,
         "-map", "[out]", "-frames:v", "1", "-q:v", "4", str(dst)],
        None, cancel,
    )
    if not dst.is_file():
        raise EngineError("ffmpeg_failed", "Preview frame was not created", 500)
    return dst


def render_clip(spec: RenderSpec, dst: Path, cancel: threading.Event, max_seconds: float | None = None) -> Path:
    """Compose the clip into an H.264 file (export presets/queue: stage 6)."""
    dur = min(spec.duration, max_seconds) if max_seconds else spec.duration
    extra, graph = build_graph(spec)
    dst.parent.mkdir(parents=True, exist_ok=True)
    _run_ffmpeg(
        ["-ss", f"{spec.start:.3f}", "-t", f"{dur:.3f}", "-i", str(spec.video), *extra, "-filter_complex", graph,
         "-map", "[out]", "-map", "0:a?", "-t", f"{dur:.3f}", "-c:v", "libx264", "-preset", "veryfast", "-crf", "23",
         "-c:a", "aac", "-b:a", "160k", str(dst)],
        dur, cancel,
    )
    return dst


def probe_size(path: Path) -> tuple[int, int]:
    out = subprocess.run(
        [require_tool("ffprobe"), "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=width,height",
         "-of", "csv=p=0", str(path)],
        capture_output=True, text=True, creationflags=NO_WINDOW,
    ).stdout.strip()
    w, h = out.split(",")[:2]
    return int(w), int(h)
