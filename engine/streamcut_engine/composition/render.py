"""The ffmpeg filter graph (crop / scale / overlay / stack) built from geometry.plan().

One builder serves the single-frame preview, the editor proxy and the export. Previews are the
full-size frame scaled down at the very end (`RenderSpec.scale_to`), so they match the export
pixel for pixel, subtitles included (ASS burned by libass; the editor draws the same ASS with JASSUB).
"""

from __future__ import annotations

import subprocess
import threading
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

from ..errors import EngineError
from ..media.ffmpeg import _run_ffmpeg
from ..media.tools import NO_WINDOW, require_tool
from ..schemas import ClipComposition, CropTrack, LayoutKind, OverlayBox
from . import geometry as geo
from .geometry import SCALE_FLAGS, even


# Bump when the filter graph changes: cached preview frames and proxies are keyed by it.
GRAPH_VERSION = 8  # 5: watermark overlay, 6: background music mix, 7: emoji over phrases, 8: blur/dim settings


@dataclass
class BackgroundInput:
    kind: str  # blur | color | image | video
    path: Path | None = None
    color: str = "0x0b0b0f"
    blur: int = 50  # 0..100: boxblur radius 0..10 on the quarter-size copy (50 ~ boxblur=20:2 at full size)
    dim: int = 15  # % darkening: eq=brightness=-dim/100


@dataclass
class MusicInput:
    path: Path
    gain_expr: str  # ffmpeg volume expression of the output time (ducking included)
    offset: float = 0.0  # start position in the music file


@dataclass(frozen=True)
class EmojiOverlay:
    path: Path
    start: float  # output seconds
    end: float
    x: int  # centre, output px
    y: int
    size: int


@dataclass
class RenderSpec:
    video: Path
    start: float
    end: float
    src_w: int  # decoded (auto-rotated) frame size, see geometry.SourceGeom
    src_h: int
    out_w: int  # the output frame (always computed at this size)
    out_h: int
    layout: LayoutKind
    clip: ClipComposition
    track: CropTrack | None = None
    background: BackgroundInput = field(default_factory=lambda: BackgroundInput("blur"))
    banner: Path | None = None
    banner_box: OverlayBox | None = None
    watermark: Path | None = None
    watermark_box: OverlayBox | None = None
    watermark_opacity: float = 1.0
    second_video: Path | None = None
    subtitles: Path | None = None  # ASS file in output time
    fonts_dir: Path | None = None
    segments: list[tuple[float, float]] | None = None  # kept parts, seconds from `start` (cuts)
    banner_range: tuple[float, float] | None = None  # output seconds
    has_audio: bool = True
    sar: float = 1.0  # pixel aspect of the decoded source frame
    scale_to: tuple[int, int] | None = None  # previews / proxy: the full frame scaled down at the end
    source_fps: float | None = None  # the export never exceeds it (no duplicated frames)
    music: MusicInput | None = None  # stream renders only (the editor proxy plays it separately)
    emoji: list[EmojiOverlay] = field(default_factory=list)  # drawn with the subtitles (same flag)

    @property
    def source(self) -> geo.SourceGeom:
        return geo.SourceGeom(self.src_w, self.src_h, self.sar)

    def plan(self) -> geo.Plan:
        return geo.plan(self.source, self.out_w, self.out_h, self.layout, self.clip, self.track)

    @property
    def duration(self) -> float:
        """Output duration (after cuts)."""
        if self.segments:
            return max(0.1, sum(b - a for a, b in self.segments))
        return max(0.1, self.end - self.start)

    @property
    def has_cuts(self) -> bool:
        return bool(self.segments) and len(self.segments or []) > 1

    def src_offset(self, t: float) -> float:
        """Seconds from `start` in the source for output time t."""
        if not self.segments:
            return t
        acc = 0.0
        for a, b in self.segments:
            if t <= acc + (b - a):
                return a + max(t - acc, 0.0)
            acc += b - a
        return self.segments[-1][1]


def filter_path(path: Path) -> str:
    """A file path as an ffmpeg filter option value (Windows drive colon escaped, quoted)."""
    p = str(path).replace("\\", "/")
    return "'" + p.replace("'", "'\\''").replace(":", "\\:") + "'"


# --- graph pieces from the geometry plan -------------------------------------------------


def _lerp_expr(points: tuple[tuple[float, float], ...], offset: float) -> str:
    """Piecewise-linear function of the frame time as an ffmpeg expression, rounded down to even px."""
    tv = f"(t+{offset:.3f})" if offset else "t"
    expr = f"{points[-1][1]:.2f}"
    for (t0, v0), (t1, v1) in reversed(list(zip(points, points[1:]))):
        slope = (v1 - v0) / max(t1 - t0, 1e-6)
        expr = f"if(lt({tv},{t1:.3f}),{v0:.2f}+{slope:.4f}*({tv}-{t0:.3f}),{expr})"
    expr = f"if(lt({tv},{points[0][0]:.3f}),{points[0][1]:.2f},{expr})"
    return f"2*trunc(({expr})/2)"


def window_xy(win: geo.Window, offset: float) -> tuple[str, str]:
    """crop x/y for a window: even integers when static, time expressions when it follows the face."""
    x = str(int(win.xs[0][1])) if len(win.xs) == 1 else f"'{_lerp_expr(win.xs, offset)}'"
    y = str(int(win.ys[0][1])) if len(win.ys) == 1 else f"'{_lerp_expr(win.ys, offset)}'"
    return x, y


def view_chain(src: str, view: geo.View, offset: float, label: str) -> str:
    """crop (source px) -> scale to the view's foreground (lanczos) [-> unsharp] -> setsar=1."""
    win = view.window
    x, y = window_xy(win, offset)
    chain = f"[{src}]crop={win.w}:{win.h}:x={x}:y={y},scale={view.fg.w}:{view.fg.h}:flags={SCALE_FLAGS}"
    if view.sharpen:
        chain += ",unsharp=5:5:0.6:5:5:0.0"
    return chain + f",setsar=1[{label}]"


def overlay_px(box: OverlayBox, out_w: int, out_h: int) -> tuple[int, int, int]:
    """(x, y, width) in output pixels from % coordinates."""
    return int(round(box.x / 100 * out_w)), int(round(box.y / 100 * out_h)), even(box.w / 100 * out_w)


# --- audio -------------------------------------------------------------------------

MIX_FORMAT = "aformat=sample_fmts=fltp:sample_rates=48000:channel_layouts=stereo"


def music_input_args(spec: RenderSpec) -> list[str]:
    """Input arguments of the music file (looped, from its offset)."""
    if spec.music is None:
        return []
    return ["-stream_loop", "-1", "-ss", f"{spec.music.offset:.3f}", "-i", str(spec.music.path)]


def music_parts(spec: RenderSpec, voice: str | None, idx: int) -> tuple[list[str], str | None]:
    """Filters mixing the music input `idx` under the voice label; returns (parts, final audio label)."""
    if spec.music is None:
        return [], voice
    parts = [f"[{idx}:a]atrim=0:{spec.duration:.3f},asetpts=PTS-STARTPTS,{MIX_FORMAT},"
             f"volume='{spec.music.gain_expr}':eval=frame[mus]"]
    if voice is None:
        return parts, "mus"
    parts.append(f"[{voice}]{MIX_FORMAT}[voice]")
    parts.append("[voice][mus]amix=inputs=2:duration=first:normalize=0[amixed]")
    return parts, "amixed"


def _voice_label(spec: RenderSpec) -> str | None:
    if not spec.has_audio:
        return None
    return "aout" if spec.has_cuts else "0:a"


def _audio_out(spec: RenderSpec) -> str | None:
    """Final audio label of a stream graph before audio_filter."""
    if spec.music is not None:
        return "amixed" if spec.has_audio else "mus"
    return _voice_label(spec)


# --- emoji ---------------------------------------------------------------------------


def _emoji_parts(spec: RenderSpec, parts: list[str], add_input: Callable[[list[str]], int], last: str,
                 offset: float, stream: bool) -> str:
    """One looped input per emoji file, split for each of its phrases, overlaid while the phrase is on screen."""
    shown = spec.emoji if stream else [e for e in spec.emoji if e.start <= offset < e.end]
    by_file: dict[Path, list[EmojiOverlay]] = {}
    for e in shown:
        by_file.setdefault(e.path, []).append(e)
    n = 0
    for path, items in by_file.items():
        idx = add_input(["-loop", "1", "-i", str(path)] if stream else ["-i", str(path)])
        size = items[0].size
        labels = [f"em{n + i}" for i in range(len(items))]
        split = f",split={len(items)}" if len(items) > 1 else ""
        parts.append(f"[{idx}:v]format=rgba,scale={size}:{size}:flags=lanczos{split}" + "".join(f"[{x}]" for x in labels))
        for label, e in zip(labels, items):
            enable = f":enable='between(t,{e.start:.3f},{e.end:.3f})'" if stream else ""
            shortest = ":shortest=1" if stream else ""
            out = f"w{label}"
            parts.append(f"[{last}][{label}]overlay={e.x - e.size // 2}:{e.y - e.size // 2}:format=auto{shortest}{enable}[{out}]")
            last = out
        n += len(items)
    return last


# --- filter graph --------------------------------------------------------------


def build_graph(
    spec: RenderSpec, offset: float = 0.0, with_banner: bool = True, with_subtitles: bool = True,
    stream: bool = False, audio_filter: str | None = None, fps: int | None = None,
) -> tuple[list[str], str]:
    """Returns (extra input args, filter_complex) producing [out] of out_w x out_h.

    stream=True: a whole-clip render (cuts are applied with trim+concat; audio -> [aout]).
    Otherwise a single frame at output time `offset` (the input is already seeked there).
    audio_filter (stream only, e.g. loudnorm): applied to the final audio -> [afin].
    fps (stream only): the frame rate is set right after the decoder, so a 60 fps source exported at
    30 fps is cropped, scaled and overlaid only for the frames that are kept (half the filter work).
    """
    W, H = even(spec.out_w), even(spec.out_h)
    inputs: list[str] = []
    parts: list[str] = []
    next_input = 1
    src = "0:v"
    if stream and fps:
        parts.append(f"[0:v]fps={fps}[vrate]")
        src = "vrate"
    if stream and spec.has_cuts:
        segs = spec.segments or []
        n = len(segs)
        parts.append(f"[{src}]split={n}" + "".join(f"[vs{i}]" for i in range(n)))
        if spec.has_audio:
            parts.append(f"[0:a]asplit={n}" + "".join(f"[as{i}]" for i in range(n)))
        for i, (a, b) in enumerate(segs):
            parts.append(f"[vs{i}]trim=start={a:.3f}:end={b:.3f},setpts=PTS-STARTPTS[vc{i}]")
            if spec.has_audio:
                parts.append(f"[as{i}]atrim=start={a:.3f}:end={b:.3f},asetpts=PTS-STARTPTS[ac{i}]")
        if spec.has_audio:
            parts.append("".join(f"[vc{i}][ac{i}]" for i in range(n)) + f"concat=n={n}:v=1:a=1[vsrc][aout]")
        else:
            parts.append("".join(f"[vc{i}]" for i in range(n)) + f"concat=n={n}:v=1:a=0[vsrc]")
        src = "vsrc"

    def add_input(args: list[str]) -> int:
        nonlocal next_input
        inputs.extend(args)
        next_input += 1
        return next_input - 1

    plan = spec.plan()
    source = spec.source
    main = plan.main
    blur_bg = main.needs_background and (
        spec.background.kind == "blur" or (spec.background.kind in ("image", "video") and spec.background.path is None))
    face_from_source = plan.face is not None and not (plan.face_from_file and spec.second_video is not None)
    # copies of the source the graph needs: main view (+ its blurred background) (+ webcam view)
    labels = ["v_main"] + (["v_bg"] if blur_bg else []) + (["v_face"] if face_from_source else [])
    if len(labels) > 1:
        parts.append(f"[{src}]split={len(labels)}" + "".join(f"[{lb}]" for lb in labels))
    else:
        labels = [src]
    feeds = dict(zip(["main", "bg", "face"] if blur_bg else ["main", "face"], labels))

    def background(box: geo.Box, label: str) -> None:
        bw, bh = box.w, box.h
        bg = spec.background
        if bg.kind == "color":
            parts.append(f"color=c={bg.color}:s={bw}x{bh}:r=30[{label}]")
        elif bg.kind in ("image", "video") and bg.path is not None:
            idx = add_input(["-loop", "1", "-i", str(bg.path)] if bg.kind == "image" else ["-stream_loop", "-1", "-i", str(bg.path)])
            parts.append(f"[{idx}:v]scale={bw}:{bh}:force_original_aspect_ratio=increase:flags={SCALE_FLAGS},"
                         f"crop={bw}:{bh},setsar=1[{label}]")
        else:  # the clip itself, covering the box: blurred small (fast, smooth) and slightly darkened
            w, h = geo.window_size(source, bw / bh)
            cover = geo.place(source, w, h, [(0.0, 0.5, 0.5)])
            x, y = window_xy(cover, offset)
            # blurred on a quarter-size copy: the same look as boxblur at full size, ~16x cheaper
            sw, sh = even(bw / 4), even(bh / 4)
            radius = min(round(bg.blur / 10), min(sw, sh) // 2 - 1)
            blur = f"boxblur={radius}:2," if radius >= 1 else ""
            dim = f"eq=brightness={-bg.dim / 100:.2f}," if bg.dim else ""
            parts.append(f"[{feeds['bg']}]crop={w}:{h}:x={x}:y={y},scale={sw}:{sh}:flags=bilinear,{blur}"
                         f"scale={bw}:{bh}:flags=bicubic,{dim}setsar=1[{label}]")

    def draw_view(view: geo.View, feed: str, label: str) -> None:
        """A view rendered to exactly its box (crop, or fit over its background)."""
        if not view.needs_background:
            parts.append(view_chain(feed, view, offset, label))
            return
        background(view.box, f"{label}_bg")
        parts.append(view_chain(feed, view, offset, f"{label}_fg"))
        parts.append(f"[{label}_bg][{label}_fg]overlay={view.fg.x - view.box.x}:{view.fg.y - view.box.y}:shortest=1[{label}]")

    def draw_face(view: geo.View, label: str) -> None:
        if not face_from_source:  # the webcam is another file: cover-scale it into the box
            idx = add_input(["-stream_loop", "-1", "-i", str(spec.second_video)])
            parts.append(f"[{idx}:v]scale={view.box.w}:{view.box.h}:force_original_aspect_ratio=increase:flags={SCALE_FLAGS},"
                         f"crop={view.box.w}:{view.box.h},setsar=1[{label}]")
        else:
            parts.append(view_chain(feeds["face"], view, offset, label))

    draw_view(main, feeds["main"], "m")
    if spec.layout == LayoutKind.split and plan.face is not None:
        draw_face(plan.face, "f")
        top, bottom = ("f", "m") if plan.face.box.y == 0 else ("m", "f")
        parts.append(f"[{top}][{bottom}]vstack=inputs=2[base]")
    elif spec.layout == LayoutKind.pip and plan.face is not None:
        draw_face(plan.face, "f0")
        face_label = "f0"
        style = plan.pip
        if style and style.border:
            parts.append(f"[f0]drawbox=x=0:y=0:w=iw:h=ih:color=white:t={style.border}[f1]")
            face_label = "f1"
        if style and style.radius:
            r = style.radius
            alpha = f"255*lte(hypot(max(0,abs(X-W/2)-(W/2-{r})),max(0,abs(Y-H/2)-(H/2-{r}))),{r})"
            parts.append(f"[{face_label}]format=rgba,geq=r='r(X,Y)':g='g(X,Y)':b='b(X,Y)':a='{alpha}'[f2]")
            face_label = "f2"
        parts.append(f"[m][{face_label}]overlay={plan.face.box.x}:{plan.face.box.y}:format=auto[base]")
    else:
        parts.append("[m]null[base]")

    last = "base"
    banner_on = with_banner and spec.banner is not None and spec.banner_box is not None and spec.banner_box.enabled
    if banner_on and not stream and spec.banner_range is not None:  # a single frame: decide statically
        banner_on = spec.banner_range[0] <= offset <= spec.banner_range[1]
    if banner_on and spec.banner is not None and spec.banner_box is not None:
        idx = add_input(["-loop", "1", "-i", str(spec.banner)] if stream else ["-i", str(spec.banner)])
        bx, by, bw = overlay_px(spec.banner_box, W, H)
        enable = ""
        if stream and spec.banner_range is not None:
            enable = f":enable='between(t,{spec.banner_range[0]:.3f},{spec.banner_range[1]:.3f})'"
        parts.append(f"[{idx}:v]scale={bw}:-1,format=rgba[bn]")
        shortest = ":shortest=1" if stream else ""  # the looped image would never end
        parts.append(f"[{last}][bn]overlay={bx}:{by}:format=auto{shortest}{enable}[withbn]")
        last = "withbn"
    wm_box = spec.watermark_box
    if with_banner and spec.watermark is not None and wm_box is not None and wm_box.enabled:  # same rule as the banner
        idx = add_input(["-loop", "1", "-i", str(spec.watermark)] if stream else ["-i", str(spec.watermark)])
        wx, wy, ww = overlay_px(wm_box, W, H)
        alpha = f",colorchannelmixer=aa={spec.watermark_opacity:.2f}" if spec.watermark_opacity < 0.999 else ""
        parts.append(f"[{idx}:v]scale={ww}:-1,format=rgba{alpha}[wm]")
        shortest = ":shortest=1" if stream else ""
        parts.append(f"[{last}][wm]overlay={wx}:{wy}:format=auto{shortest}[withwm]")
        last = "withwm"
    if with_subtitles and spec.subtitles is not None:
        fonts = f":fontsdir={filter_path(spec.fonts_dir)}" if spec.fonts_dir else ""
        shift = f"setpts=PTS+{offset:.3f}/TB," if offset and not stream else ""
        parts.append(f"[{last}]{shift}subtitles=filename={filter_path(spec.subtitles)}{fonts}[withsub]")
        last = "withsub"
    if with_subtitles and spec.emoji:
        last = _emoji_parts(spec, parts, add_input, last, offset, stream)
    if spec.scale_to:  # previews / proxy: the export frame, only smaller
        sw, sh = spec.scale_to
        parts.append(f"[{last}]scale={even(sw)}:{even(sh)}:flags={SCALE_FLAGS}[scaled]")
        last = "scaled"
    parts.append(f"[{last}]format=yuv420p[out]")
    if stream and spec.music is not None:
        idx = add_input(music_input_args(spec))
        mparts, _ = music_parts(spec, _voice_label(spec), idx)
        parts.extend(mparts)
    label = _audio_out(spec) if stream else None
    if stream and audio_filter and label:
        parts.append(f"[{label}]{audio_filter}[afin]")
    return inputs, ";".join(parts)


def audio_label(spec: RenderSpec, audio_filter: str | None) -> list[str]:
    """-map arguments for the audio of a stream render."""
    label = _audio_out(spec)
    if label is None:
        return []
    if audio_filter:
        return ["-map", "[afin]"]
    return ["-map", "0:a?"] if label == "0:a" else ["-map", f"[{label}]"]


def render_preview(
    spec: RenderSpec, at: float, dst: Path, cancel: threading.Event, with_banner: bool = False,
    with_subtitles: bool = True,
) -> Path:
    """One composed frame at `at` seconds into the clip (JPEG)."""
    at = min(max(at, 0.0), spec.duration - 0.05)
    extra, graph = build_graph(spec, offset=at, with_banner=with_banner, with_subtitles=with_subtitles)
    dst.parent.mkdir(parents=True, exist_ok=True)
    _run_ffmpeg(
        ["-ss", f"{spec.start + spec.src_offset(at):.3f}", "-i", str(spec.video), *extra, "-filter_complex", graph,
         "-map", "[out]", "-frames:v", "1", "-q:v", "4", str(dst)],
        None, cancel,
    )
    if not dst.is_file():
        raise EngineError("ffmpeg_failed", "Preview frame was not created", 500)
    return dst


def clip_args(
    spec: RenderSpec, out_path: Path, max_seconds: float | None = None, *,
    with_overlays: bool = True, preset: str = "veryfast", crf: int = 23,
    video_args: list[str] | None = None, audio_args: list[str] | None = None, audio_filter: str | None = None,
    fps: int | None = None, container_args: list[str] | None = None,
) -> tuple[list[str], float]:
    """ffmpeg arguments (after the global flags) of a whole-clip render, and its output duration."""
    dur = min(spec.duration, max_seconds) if max_seconds else spec.duration
    src_dur = spec.segments[-1][1] if spec.has_cuts and spec.segments else spec.end - spec.start
    extra, graph = build_graph(spec, with_banner=with_overlays, with_subtitles=with_overlays, stream=True,
                               audio_filter=audio_filter, fps=fps)
    audio = audio_label(spec, audio_filter)
    vargs = video_args or ["-c:v", "libx264", "-preset", preset, "-crf", str(crf), "-pix_fmt", "yuv420p"]
    aargs = (audio_args or ["-c:a", "aac", "-b:a", "160k"]) if audio else []
    rate = ["-r", str(fps), "-fps_mode", "cfr"] if fps else []
    cargs = ["-movflags", "+faststart"] if container_args is None else container_args
    args = ["-ss", f"{spec.start:.3f}", "-t", f"{src_dur:.3f}", "-i", str(spec.video), *extra, "-filter_complex", graph,
            "-map", "[out]", *audio, "-t", f"{dur:.3f}", *vargs, *rate, *aargs, *cargs, str(out_path)]
    return args, dur


def run_clip(args: list[str], dur: float, dst: Path, cancel: threading.Event,
             on_progress: Callable[[float], None] | None = None) -> Path:
    """Run clip_args() output (written to a .part file) and move it into place atomically."""
    tmp = Path(args[-1])
    dst.parent.mkdir(parents=True, exist_ok=True)
    try:
        _run_ffmpeg(args, dur, cancel, on_progress)
    except BaseException:
        tmp.unlink(missing_ok=True)  # never leave half-written files next to finished clips
        raise
    if not tmp.is_file():
        raise EngineError("ffmpeg_failed", "Clip was not rendered", 500)
    tmp.replace(dst)
    return dst


def part_path(dst: Path) -> Path:
    return dst.with_name(dst.stem + ".part" + dst.suffix)


def render_clip(
    spec: RenderSpec, dst: Path, cancel: threading.Event, max_seconds: float | None = None, *,
    with_overlays: bool = True, preset: str = "veryfast", crf: int = 23,
    on_progress: Callable[[float], None] | None = None,
    video_args: list[str] | None = None, audio_args: list[str] | None = None, audio_filter: str | None = None,
    fps: int | None = None, container_args: list[str] | None = None,
) -> Path:
    """Compose the clip into a file. with_overlays=False renders the editor proxy (overlays drawn by the editor)."""
    args, dur = clip_args(spec, part_path(dst), max_seconds, with_overlays=with_overlays, preset=preset, crf=crf,
                          video_args=video_args, audio_args=audio_args, audio_filter=audio_filter, fps=fps,
                          container_args=container_args)
    return run_clip(args, dur, dst, cancel, on_progress)


def probe_size(path: Path) -> tuple[int, int]:
    out = subprocess.run(
        [require_tool("ffprobe"), "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=width,height",
         "-of", "csv=p=0", str(path)],
        capture_output=True, text=True, creationflags=NO_WINDOW,
    ).stdout.strip()
    w, h = out.split(",")[:2]
    return int(w), int(h)
