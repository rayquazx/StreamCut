"""«Весь экран» (fit): the whole frame over a blurred background, overlays in the bands, old projects unchanged."""

from __future__ import annotations

import json

import pytest

from streamcut_engine.composition import geometry as geo
from streamcut_engine.composition import safezones
from streamcut_engine.composition.render import BackgroundInput, RenderSpec, build_graph
from streamcut_engine.export.command import output_fps
from streamcut_engine.projects import ProjectStore
from streamcut_engine.schemas import ClipComposition, FillMode, LayoutKind, SafePlatform

from .analysis_fakes import speechy
from .test_analysis_pipeline import cfg_dir, make_ready_project  # noqa: F401
from .test_composition_api import comp  # noqa: F401

W, H = 1080, 1920
SRC = geo.SourceGeom(1920, 1080)
SUB_H, HOOK_H = 0.09 * H, 0.08 * H


def _fit(y: float, zoom: float = 1.0) -> geo.View:
    clip = ClipComposition(fill=FillMode.fit, fit_y=y, fit_zoom=zoom)
    return geo.plan(SRC, W, H, LayoutKind.clean, clip, None).main


@pytest.mark.parametrize("platform", list(SafePlatform))
@pytest.mark.parametrize("y", [0.5, 0.35])
@pytest.mark.parametrize("zoom", [1.0, 1.3])
def test_overlays_stay_inside_the_safe_area(platform, y, zoom):
    zones = {z.side: z.px for z in safezones.zones_px(platform, W, H)[0]}
    main = _fit(y, zoom)
    sub_y, hook_y, hook_h = geo.fit_overlays(main, H, zones["top"], zones["bottom"], SUB_H, HOOK_H)
    top, bottom = zones["top"], H - zones["bottom"]
    assert top <= sub_y and sub_y + SUB_H <= bottom + 0.5
    assert hook_y == top and hook_h >= HOOK_H
    if bottom - (main.fg.y + main.fg.h) >= SUB_H:  # room in the band: never over the game
        assert sub_y >= main.fg.y + main.fg.h
    if main.fg.y - top >= HOOK_H:
        assert hook_y + hook_h <= main.fg.y


def test_slightly_above_centre_leaves_both_bands_for_tiktok():
    main = _fit(0.35)
    assert (main.fg.w, main.fg.h) == (1080, 608)
    sub_y, hook_y, hook_h = geo.fit_overlays(main, H, 240, 660, SUB_H, HOOK_H)
    assert sub_y >= main.fg.y + main.fg.h and sub_y + SUB_H <= 1260  # between the game and the caption bar
    assert hook_y == 240 and hook_y + hook_h <= main.fg.y            # the whole band between the top bar and the game


def test_no_bands_no_auto_placement():
    crop = geo.plan(SRC, W, H, LayoutKind.clean, ClipComposition(fill=FillMode.crop), None).main
    assert geo.fit_overlays(crop, H, 240, 660, SUB_H, HOOK_H) is None
    wide = geo.plan(SRC, 1920, 1080, LayoutKind.clean, ClipComposition(fill=FillMode.fit), None).main
    assert geo.fit_overlays(wide, 1080, 0, 0, SUB_H, HOOK_H) is None


def test_background_blur_and_dim_in_the_graph(tmp_path):
    clip = ClipComposition(fill=FillMode.fit, fit_y=0.35)

    def graph(bg: BackgroundInput) -> str:
        spec = RenderSpec(video=tmp_path / "v.mp4", start=0, end=5, src_w=1920, src_h=1080, sar=1.0,
                          out_w=W, out_h=H, layout=LayoutKind.clean, clip=clip, track=None, background=bg)
        return build_graph(spec)[1]

    g = graph(BackgroundInput("blur", blur=50, dim=15))
    assert "boxblur=5:2" in g and "eq=brightness=-0.15" in g
    g = graph(BackgroundInput("blur", blur=0, dim=0))
    assert "boxblur" not in g and "brightness" not in g
    assert "color=c=0x000000" in graph(BackgroundInput("color", color="0x000000"))


def test_output_fps_as_source():
    assert output_fps(0, 59.94) == 60 and output_fps(0, 30) == 30 and output_fps(0, None) == 30
    assert output_fps(0, 25) == 25  # never above the source
    assert output_fps(60, 30) == 30


def test_old_projects_keep_crop_and_the_old_background(projects_dir, cfg_dir):  # noqa: F811
    pid = make_ready_project(projects_dir, speechy(5), None)
    store = ProjectStore(projects_dir)
    assert store.load(pid).composition.fill == FillMode.fit  # a new project
    file = projects_dir / pid / "project.json"
    data = json.loads(file.read_text(encoding="utf-8"))
    for key in ("fill", "bg_blur", "bg_dim", "background_color"):  # saved by an older version
        data["composition"].pop(key)
    file.write_text(json.dumps(data), encoding="utf-8")
    old = store.load(pid).composition
    assert (old.fill, old.bg_blur, old.bg_dim) == (FillMode.crop, 100, 8)


def test_new_project_defaults_to_fit_with_overlays_in_the_bands(comp):  # noqa: F811
    c, pid, mid, _ = comp
    batch = c.get(f"/projects/{pid}/composition").json()
    assert batch["fill"] == "fit" and batch["bg_blur"] == 50 and batch["bg_dim"] == 15
    view = c.get(f"/projects/{pid}/clips/{mid}/composition").json()
    assert view["clip"]["fill"] == "fit" and view["auto_overlays"] == ["subtitles", "hook"]
    assert view["warnings"] == []
    main = view["geometry"]["main"]
    clip = view["clip"]
    clip["fit_y"] = 0.35
    view = c.put(f"/projects/{pid}/clips/{mid}/composition", json={**clip, "subtitles": None, "hook": None}).json()
    fg = view["geometry"]["main"]["fg"]
    assert view["clip"]["subtitles"]["y"] / 100 * 1920 >= fg["y"] + fg["h"] - 1  # under the game
    hook = view["clip"]["hook"]
    assert (hook["y"] + hook["h"]) / 100 * 1920 <= fg["y"] + 1  # above it
    assert view["warnings"] == [] and main is not None
    # moved by hand: no longer automatic, the position is kept
    clip = view["clip"]
    clip["subtitles"]["y"] = 40
    view = c.put(f"/projects/{pid}/clips/{mid}/composition", json=clip).json()
    assert view["auto_overlays"] == [] and view["clip"]["subtitles"]["y"] == 40
    # a coloured background of the user's own
    batch.update(background_id="color", background_color="#123456")
    assert c.put(f"/projects/{pid}/composition", json=batch).json()["background_color"] == "#123456"
    r = c.get(f"/projects/{pid}/clips/{mid}/preview?t=2")
    assert r.status_code == 200 and r.content[:2] == b"\xff\xd8"


def test_a_long_hook_shrinks_to_its_band_a_short_one_does_not():
    from streamcut_engine.schemas import OverlayBox
    from streamcut_engine.subtitles import ass
    from streamcut_engine.subtitles.styles import list_styles

    style = next(s for s in list_styles() if s.id == "classic")
    band = OverlayBox(x=8, y=12.5, w=84, h=10.7)  # TikTok, «чуть выше»: 240..446 px
    long_ = ass._hook_event("Mastering Minecraft Sounds Funny and a lot more words here", band, style, 3, W, H)
    short = ass._hook_event("GG", band, style, 3, W, H)
    assert "\\fscx" in long_ and "\\fscx" not in short
    cy = int(long_.split("\\pos(")[1].split(",")[1].split(")")[0])
    assert cy == round((12.5 + 10.7 / 2) / 100 * H)  # centred in the band
    old = ass._hook_event("GG", OverlayBox(x=8, y=30, w=84), style, 3, W, H)  # no height: as before
    assert "\\fscx" not in old
