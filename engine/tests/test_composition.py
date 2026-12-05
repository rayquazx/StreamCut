import json
import subprocess
import threading
from pathlib import Path

import numpy as np
import pytest

from streamcut_engine.composition import safezones
from streamcut_engine.composition.assets import banner_info
from streamcut_engine.composition.faces import Face
from streamcut_engine.composition import geometry as geo
from streamcut_engine.composition.render import (
    RenderSpec,
    build_graph,
    overlay_px,
    probe_size,
    render_clip,
    render_preview,
)
from streamcut_engine.composition.track import build_track
from streamcut_engine.media.tools import NO_WINDOW, find_tool
from streamcut_engine.schemas import (
    ClipComposition,
    CropMode,
    FillMode,
    LayoutKind,
    OverlayBox,
    PipParams,
    SafePlatform,
    SplitParams,
)

FACE = Face(x=100 / 1280, y=300 / 720, w=100 / 1280, h=100 / 720, score=0.92)
CFG = {"track_match": 0.08, "min_presence": 0.3, "max_pan_pct_per_s": 6.0, "facecam_scale": 3.2}


def ff(args: list[str]) -> None:
    ffmpeg = find_tool("ffmpeg")
    if ffmpeg is None:
        pytest.skip("ffmpeg not installed")
    subprocess.run([ffmpeg, "-nostdin", "-loglevel", "error", "-y", *args], check=True, creationflags=NO_WINDOW)


@pytest.fixture(scope="module")
def face_video(tmp_path_factory) -> Path:
    """6 s black 1280x720 with a white 'face' square at x=100..200, y=300..400, plus a tone."""
    path = tmp_path_factory.mktemp("comp") / "face.mp4"
    ff(["-f", "lavfi", "-i", "color=c=black:s=1280x720:r=25", "-f", "lavfi", "-i", "sine=frequency=330",
        "-t", "6", "-vf", "drawbox=x=100:y=300:w=100:h=100:color=white:t=fill",
        "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest", str(path)])
    return path


def spec(video: Path, layout=LayoutKind.clean, clip=None, track=None, out=(1080, 1920), **kw) -> RenderSpec:
    return RenderSpec(video=video, start=0.0, end=2.0, src_w=1280, src_h=720, out_w=out[0], out_h=out[1],
                      layout=layout, clip=clip or ClipComposition(), track=track, **kw)


def steady_track(n=6):
    return build_track([[FACE]] * n, 1.0, CFG)


# --- track -----------------------------------------------------------------------


def test_track_prefers_persistent_face_over_brighter_transient():
    transient = Face(x=0.5, y=0.2, w=0.2, h=0.4, score=0.99)
    dets = [[FACE, transient] if k in (2, 3) else [FACE] for k in range(10)]
    track = build_track(dets, 1.0, CFG)
    assert track.source == "face"
    assert track.frames_with_face == 10
    assert track.confidence == pytest.approx(0.92)
    assert all(abs(p.cx - FACE.cx) < 0.01 for p in track.points)
    assert track.facecam is not None and track.facecam.w == pytest.approx(FACE.w * 3.2)


def test_track_is_smooth_and_fills_gaps():
    rng = np.random.default_rng(1)
    # the streamer leans across the frame (0.05 per keyframe) with detector jitter; frame 3 has no face
    moving = [[Face(x=0.1 + 0.05 * k + rng.normal(0, 0.01), y=0.4, w=0.05, h=0.1, score=0.9)] if k != 3 else [] for k in range(12)]
    track = build_track(moving, 1.0, CFG)
    pts = track.points
    for a, b in zip(pts, pts[1:]):
        speed = abs(b.cx - a.cx) / (b.t - a.t)
        assert speed <= 0.06 + 1e-6  # max_pan_pct_per_s
    assert track.frames_with_face == 11


def test_no_face_gives_centre():
    track = build_track([[] for _ in range(5)], 1.0, CFG)
    assert track.source == "center"
    assert {(p.cx, p.cy) for p in track.points} == {(0.5, 0.5)}


# --- geometry ----------------------------------------------------------------------


def test_window_size_9x16_from_16x9():
    assert geo.window_size(geo.SourceGeom(1920, 1080), 9 / 16) == (608, 1080)
    assert geo.window_size(geo.SourceGeom(1280, 720), 1.0) == (720, 720)
    assert geo.window_size(geo.SourceGeom(720, 1280), 16 / 9) == (720, 406)  # 405 -> even, halves up (yuv420p)


def test_face_centre_stays_inside_crop():
    s = spec(Path("x.mp4"), track=steady_track())
    win = s.plan().main.window
    face_px = FACE.cx * 1280
    assert all(x <= face_px <= x + win.w for _, x in win.xs)
    assert all(0 <= x <= 1280 - win.w for _, x in win.xs)


def test_overlay_position_is_relative_to_format():
    box = OverlayBox(x=30, y=16, w=40)
    x1, y1, w1 = overlay_px(box, 1080, 1920)
    x2, y2, w2 = overlay_px(box, 1080, 1080)
    assert (x1 / 1080, y1 / 1920) == pytest.approx((x2 / 1080, y2 / 1080), abs=1e-3)  # whole pixels
    assert w1 == w2 == 432


# --- rendering (ffprobe) -------------------------------------------------------------


def test_clean_9x16_render_size(face_video, tmp_path):
    out = render_clip(spec(face_video, track=steady_track()), tmp_path / "clean.mp4", threading.Event(), max_seconds=1)
    assert probe_size(out) == (1080, 1920)


@pytest.mark.parametrize("layout,clip", [
    (LayoutKind.split, ClipComposition(split=SplitParams(ratio=0.6))),
    (LayoutKind.pip, ClipComposition(pip=PipParams(corner="tl", size=30))),
    (LayoutKind.clean, ClipComposition(fill=FillMode.fit)),
])
def test_layouts_output_size(face_video, tmp_path, layout, clip):
    out = render_clip(spec(face_video, layout=layout, clip=clip, track=steady_track(), out=(1080, 1080)),
                      tmp_path / f"{layout.value}.mp4", threading.Event(), max_seconds=1)
    assert probe_size(out) == (1080, 1080)


def _frame(path: Path) -> np.ndarray:
    raw = subprocess.run([find_tool("ffmpeg"), "-loglevel", "error", "-i", str(path), "-f", "rawvideo", "-pix_fmt", "gray", "-"],
                         capture_output=True, creationflags=NO_WINDOW).stdout
    w, h = probe_size(path)
    return np.frombuffer(raw, np.uint8)[: w * h].reshape(h, w)


def test_face_crop_keeps_the_face_in_frame(face_video, tmp_path):
    face = _frame(render_preview(spec(face_video, track=steady_track(), out=(270, 480)), 1.0, tmp_path / "f.jpg", threading.Event()))
    centre_clip = ClipComposition(crop_mode=CropMode.center)
    centre = _frame(render_preview(spec(face_video, clip=centre_clip, out=(270, 480)), 1.0, tmp_path / "c.jpg", threading.Event()))
    assert (face > 200).mean() > 0.02  # the white square (~3.4 % of the frame) is visible
    assert (centre > 200).mean() < 0.001  # centre crop misses it


def test_split_puts_facecam_at_the_bottom(face_video, tmp_path):
    out = render_preview(spec(face_video, layout=LayoutKind.split, track=steady_track(), out=(270, 480)), 1.0,
                         tmp_path / "s.jpg", threading.Event())
    img = _frame(out)
    top, bottom = img[: img.shape[0] // 2], img[img.shape[0] // 2 :]
    assert (bottom > 200).mean() > (top > 200).mean()


def test_banner_overlay_and_alpha_check(face_video, tmp_path):
    rgba = tmp_path / "banner.png"
    ff(["-f", "lavfi", "-i", "color=c=red@0.5:s=400x100,format=rgba", "-frames:v", "1", str(rgba)])
    opaque = tmp_path / "opaque.png"
    ff(["-f", "lavfi", "-i", "color=c=red:s=400x100", "-frames:v", "1", "-pix_fmt", "rgb24", str(opaque)])
    assert banner_info(rgba).has_alpha is True
    info = banner_info(opaque)
    assert info.has_alpha is False and info.warning == "no_alpha"
    s = spec(face_video, track=steady_track(), banner=rgba, banner_box=OverlayBox(x=10, y=10, w=80), out=(270, 480))
    extra, graph = build_graph(s)
    assert str(rgba) in extra and "overlay=" in graph
    render_preview(s, 0.5, tmp_path / "b.jpg", threading.Event(), with_banner=True)


# --- safe zones ------------------------------------------------------------------------


def test_safe_zones_flag_overlays_in_button_areas():
    bottom_banner = OverlayBox(x=10, y=85, w=40)  # deep in the caption zone
    middle = OverlayBox(x=10, y=40, w=40)
    right_edge = OverlayBox(x=80, y=40, w=18)
    w = safezones.check({"banner": (bottom_banner, 4.0), "subtitles": (middle, None)}, SafePlatform.tiktok, 1080, 1920)
    assert [(x.overlay, x.side) for x in w] == [("banner", "bottom")]
    w = safezones.check({"banner": (right_edge, 2.0)}, SafePlatform.tiktok, 1080, 1920)
    assert [x.side for x in w] == ["right"]
    assert safezones.check({"banner": (OverlayBox(x=10, y=2, w=30), 3.0)}, SafePlatform.reels, 1080, 1920)[0].side == "top"


def test_safe_zones_scale_and_mark_approximate():
    zones, approx = safezones.zones_px(SafePlatform.tiktok, 1080, 1920)
    assert {z.side: z.px for z in zones} == {"top": 240, "bottom": 660, "right": 300} and not approx
    zones, approx = safezones.zones_px(SafePlatform.tiktok, 1080, 1080)
    assert approx and {z.side: z.px for z in zones}["top"] == 135
