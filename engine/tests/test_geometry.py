"""geometry.plan(): the single source of the 16:9 -> 9:16 / 1:1 / 16:9 geometry (preview == export)."""

import threading

import pytest

from streamcut_engine.composition import geometry as geo
from streamcut_engine.composition.render import BackgroundInput, RenderSpec, build_graph, render_clip, render_preview
from streamcut_engine.export.command import output_fps
from streamcut_engine.schemas import ClipComposition, CropPoint, CropTrack, LayoutKind, RelRect

from . import geometry_lab as lab

FULL_HD = geo.SourceGeom(1920, 1080)


def all_even(*values: int) -> bool:
    return all(v % 2 == 0 for v in values)


# --- source probing ------------------------------------------------------------------------


def test_probe_stream_applies_sar_and_rotation():
    s = geo.parse_probe_stream({"width": 1440, "height": 1080, "sample_aspect_ratio": "4:3"})
    assert (s.width, s.height, s.sar) == (1440, 1080, pytest.approx(4 / 3))
    assert s.display_size == (1920, 1080)
    phone = geo.parse_probe_stream({"width": 1920, "height": 1080, "side_data_list": [{"rotation": -90}]})
    assert (phone.width, phone.height, phone.display_size) == (1080, 1920, (1080, 1920))  # decoded frame is portrait
    legacy = geo.parse_probe_stream({"width": 1920, "height": 1080, "tags": {"rotate": "90"}})
    assert (legacy.width, legacy.height) == (1080, 1920)
    assert geo.parse_probe_stream({"width": 1280, "height": 720, "sample_aspect_ratio": "0:1"}).sar == 1.0


# --- crop ("Кроп") ---------------------------------------------------------------------------


def test_1080p_to_9x16_crops_608x1080_and_upscales():
    p = geo.plan(FULL_HD, 1080, 1920, LayoutKind.clean, ClipComposition(crop_mode="center"), None)
    win = p.main.window
    assert (win.w, win.h) == (608, 1080)  # 1080 * 9/16 = 607.5 -> 608
    assert win.xs == ((0.0, 656.0),) and win.ys == ((0.0, 0.0),)  # centred, even
    assert p.main.upscale == pytest.approx(1.778, abs=1e-3)
    assert ("upscale", {"factor": 1.78, "source_height": 1080, "crop_height": 1080}) in p.notices


@pytest.mark.parametrize("src,expected", [
    (geo.SourceGeom(1280, 720), (406, 720)),
    (geo.SourceGeom(2560, 1440), (810, 1440)),
    (geo.SourceGeom(3840, 2160), (1216, 2160)),
    (geo.SourceGeom(1366, 768), (432, 768)),
    (geo.SourceGeom(1440, 1080, 4 / 3), (456, 1080)),  # anamorphic: 608 display px = 456 stored px
])
def test_crop_window_for_any_source(src, expected):
    p = geo.plan(src, 1080, 1920, LayoutKind.clean, ClipComposition(crop_mode="center"), None)
    win = p.main.window
    assert (win.w, win.h) == expected
    assert all_even(win.w, win.h, int(win.xs[0][1]), int(win.ys[0][1]))
    display_aspect = win.w * src.sar / win.h
    assert display_aspect == pytest.approx(9 / 16, rel=0.01)  # no stretching
    assert ("upscale" in [c for c, _ in p.notices]) == (p.main.upscale > geo.UPSCALE_WARN)


def test_4k_has_no_upscale_warning():
    p = geo.plan(geo.SourceGeom(3840, 2160), 1080, 1920, LayoutKind.clean, ClipComposition(crop_mode="center"), None)
    assert p.main.upscale < 1 and p.notices == []


def test_manual_crop_position_and_zoom_stay_inside_the_frame():
    clip = ClipComposition(crop_mode="manual", manual_x=0.0, zoom=1.5)
    win = geo.plan(FULL_HD, 1080, 1920, LayoutKind.clean, clip, None).main.window
    assert (win.w, win.h) == (406, 720)  # 1.5x zoom
    assert win.xs[0][1] == 0.0  # clamped at the left edge
    clip = ClipComposition(crop_mode="manual", manual_x=1.0, manual_y=1.0, zoom=1.5)
    win = geo.plan(FULL_HD, 1080, 1920, LayoutKind.clean, clip, None).main.window
    assert win.xs[0][1] + win.w <= 1920 and win.ys[0][1] + win.h <= 1080


def test_face_track_moves_the_window_smoothly_and_clamped():
    track = CropTrack(source="face", points=[CropPoint(t=0, cx=0.02, cy=0.5), CropPoint(t=4, cx=0.98, cy=0.5)])
    win = geo.plan(FULL_HD, 1080, 1920, LayoutKind.clean, ClipComposition(crop_mode="face"), track).main.window
    assert win.xs == ((0.0, 0.0), (4.0, 1920.0 - 608))
    _, graph = build_graph(spec_for(ClipComposition(crop_mode="face"), track=track), stream=True)
    assert "crop=608:1080:x='2*trunc((" in graph  # time expression, rounded to even px


# --- fit ("Вписать на фон") --------------------------------------------------------------------


def test_fit_1080p_is_1080x608_centred():
    m = geo.plan(FULL_HD, 1080, 1920, LayoutKind.clean, ClipComposition(fill="fit"), None).main
    assert (m.fg.w, m.fg.h, m.fg.x, m.fg.y) == (1080, 608, 0, 656)
    assert (m.window.w, m.window.h) == (1920, 1080)  # the whole frame
    assert m.needs_background


def test_fit_position_and_zoom():
    m = geo.plan(FULL_HD, 1080, 1920, LayoutKind.clean, ClipComposition(fill="fit", fit_y=0.0), None).main
    assert m.fg.y == 0
    m = geo.plan(FULL_HD, 1080, 1920, LayoutKind.clean, ClipComposition(fill="fit", fit_zoom=1.5), None).main
    assert (m.fg.w, m.fg.h) == (1080, 912)  # 608 * 1.5, edges cut
    assert m.window.w < 1920 and m.window.h == 1080
    assert m.window.w / m.window.h == pytest.approx(m.fg.w / m.fg.h, rel=0.01)


def test_fit_anamorphic_keeps_display_aspect():
    m = geo.plan(geo.SourceGeom(1440, 1080, 4 / 3), 1080, 1920, LayoutKind.clean, ClipComposition(fill="fit"), None).main
    assert (m.fg.w, m.fg.h) == (1080, 608)


# --- layouts -------------------------------------------------------------------------------


def test_split_boxes_ratio_and_face_on_top():
    clip = ClipComposition(crop_mode="center", split={"ratio": 0.4, "face_on_top": True},
                           second={"region": RelRect(x=0.05, y=0.05, w=0.2, h=0.3)})
    p = geo.plan(FULL_HD, 1080, 1920, LayoutKind.split, clip, None)
    assert p.face is not None
    assert (p.face.box.y, p.face.box.h) == (0, 768) and (p.main.box.y, p.main.box.h) == (768, 1152)
    face_aspect = p.face.window.w / p.face.window.h
    assert face_aspect == pytest.approx(1080 / 768, rel=0.01)  # webcam widened, not stretched
    assert p.notices == []


def test_split_without_webcam_warns_instead_of_failing():
    p = geo.plan(FULL_HD, 1080, 1920, LayoutKind.split, ClipComposition(), None)
    assert ("no_facecam", {}) in p.notices and p.face is not None


def test_pip_window_corner_size_and_style():
    clip = ClipComposition(pip={"corner": "tl", "size": 30, "margin": 4, "border": True, "rounded": True},
                           second={"region": RelRect(x=0.0, y=0.0, w=0.25, h=0.25)})
    p = geo.plan(FULL_HD, 1080, 1920, LayoutKind.pip, clip, None)
    assert p.face is not None and (p.face.box.x, p.face.box.y) == (44, 44)
    assert p.face.box.w == 324 and p.face.box.h == 182  # 16:9 webcam region
    assert p.pip is not None and p.pip.border > 0 and p.pip.radius > 0


@pytest.mark.parametrize("w,h", [(1080, 1080), (1920, 1080), (2160, 3840)])
def test_other_formats_are_exact_and_even(w, h):
    for fill in ("crop", "fit"):
        p = geo.plan(FULL_HD, w, h, LayoutKind.clean, ClipComposition(fill=fill, crop_mode="center"), None)
        assert all_even(p.width, p.height, p.main.fg.w, p.main.fg.h, p.main.window.w, p.main.window.h)
        assert (p.width, p.height) == (w, h)


def test_16x9_source_to_16x9_is_as_is():
    m = geo.plan(FULL_HD, 1920, 1080, LayoutKind.clean, ClipComposition(crop_mode="center"), None).main
    assert (m.window.w, m.window.h, m.upscale) == (1920, 1080, 1.0)


# --- graph -------------------------------------------------------------------------------


def spec_for(clip: ClipComposition, layout=LayoutKind.clean, track=None, **kw) -> RenderSpec:
    return RenderSpec(video=__import__("pathlib").Path("x.mp4"), start=0, end=2, src_w=1920, src_h=1080, out_w=1080, out_h=1920,
                      layout=layout, clip=clip, track=track, has_audio=False, **kw)


def test_graph_crops_then_scales_with_lanczos_and_resets_sar():
    _, graph = build_graph(spec_for(ClipComposition(crop_mode="center")))
    assert "crop=608:1080:x=656:y=0,scale=1080:1920:flags=lanczos+accurate_rnd+full_chroma_int" in graph
    assert "setsar=1" in graph
    _, sharp = build_graph(spec_for(ClipComposition(crop_mode="center", sharpen=True)))
    assert "unsharp=" in sharp


def test_preview_is_the_export_frame_scaled_down_at_the_end():
    full = build_graph(spec_for(ClipComposition(crop_mode="center")))[1]
    preview = build_graph(spec_for(ClipComposition(crop_mode="center"), scale_to=(540, 960)))[1]
    assert preview.startswith(full.rsplit(";", 1)[0])  # identical geometry ...
    assert "scale=540:960:flags=lanczos" in preview  # ... only scaled at the very end


def test_export_fps_never_exceeds_the_source():
    assert output_fps(60, 30.0) == 30
    assert output_fps(60, 59.94) == 60
    assert output_fps(30, 29.97) == 30
    assert output_fps(30, 25.0) == 25
    assert output_fps(30, None) == 30


# --- real renders on synthetic sources (circles stay round, no bars, preview == export) ---------


@pytest.mark.parametrize("source", [s for s in lab.SOURCES if s.name in ("1080p", "anamorphic_1440x1080_sar4-3", "rotated_phone")])
@pytest.mark.parametrize("case", [c for c in lab.CASES if c.name in ("crop-centre", "fit-blur", "split-webcam-top")])
def test_render_geometry(source, case, tmp_path_factory):
    folder = tmp_path_factory.mktemp("geo")
    video = lab.make_source(source, folder)
    r = lab.run_case(source, case, video, folder)
    assert r["size_ok"], r
    assert r["sar"] in ("1:1", None, "N/A"), r
    assert r["disk_aspect"] is not None and abs(r["disk_aspect"] - 1) < 0.03, r
    assert r["bars"] == {"top": 0, "bottom": 0, "left": 0, "right": 0}, r
    assert r["psnr_preview_export"] > 33 and r["disk_shift_px"] <= 2.0, r
