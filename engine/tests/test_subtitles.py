import subprocess
import threading
from pathlib import Path

import numpy as np
import pytest

from streamcut_engine.analysis.config import Lexicon
from streamcut_engine.composition.render import RenderSpec, filter_path, render_preview
from streamcut_engine.media.tools import NO_WINDOW, find_tool
from streamcut_engine.schemas import ClipComposition, Cue, LayoutKind, OverlayBox, SubWord, TimeRange
from streamcut_engine.subtitles import cues as cue_lib
from streamcut_engine.subtitles import styles as style_lib
from streamcut_engine.subtitles.ass import ass_color, ass_time, build_ass
from streamcut_engine.subtitles.timemap import TimeMap


def words(*items: tuple[str, float, float]) -> list[SubWord]:
    return [SubWord(w=w, s=s, e=e) for w, s, e in items]


# --- time map ------------------------------------------------------------------


def test_timemap_cuts_and_round_trip():
    tm = TimeMap.build(100, 130, [TimeRange(start=110, end=115), TimeRange(start=128, end=140)])
    assert tm.segments == ((100, 110), (115, 128))
    assert tm.duration == pytest.approx(23)
    assert tm.to_out(105) == pytest.approx(5)
    assert tm.to_out(112) == pytest.approx(10)  # inside a cut -> the cut point
    assert tm.to_out(120) == pytest.approx(15)
    for t in (0, 4.5, 10, 12.25, 23):
        assert tm.to_out(tm.to_src(t)) == pytest.approx(t)
    assert tm.visible(108, 118) == [(8, 10), (10, 13)]
    assert tm.relative(100) == [(0, 10), (15, 28)]


def test_timemap_never_empty():
    tm = TimeMap.build(10, 20, [TimeRange(start=0, end=50)])
    assert tm.duration > 0


# --- phrases -------------------------------------------------------------------


def test_group_limits_pauses_and_sentences():
    ws = words(("раз", 0, 0.3), ("два", 0.3, 0.6), ("три", 0.6, 0.9), ("четыре", 0.9, 1.2),
               ("пауза.", 2.0, 2.4), ("новое", 2.5, 2.8), ("предложение", 2.8, 3.3))
    cues = cue_lib.group(ws, 3, 40, clip_end=10)
    assert [[w.w for w in c.words] for c in cues] == [["раз", "два", "три"], ["четыре"], ["пауза."], ["новое", "предложение"]]
    for a, b in zip(cues, cues[1:]):
        assert a.end <= b.start  # never overlap
    assert all(c.end - c.start >= 0.3 for c in cues)


def test_group_respects_line_width():
    ws = words(("сверхдлинноеслово", 0, 0.5), ("ещёоднодлинное", 0.5, 1.0), ("да", 1.0, 1.2))
    cues = cue_lib.group(ws, 4, 20, clip_end=5)
    assert [len(c.words) for c in cues] == [1, 2]


def test_clip_words_inside_window_only():
    segs = [{"s": 0, "e": 3, "words": [{"w": "до", "s": 0.0, "e": 0.5}, {"w": "внутри", "s": 1.2, "e": 1.8}]},
            {"s": 5, "e": 9, "words": [{"w": "после", "s": 8.6, "e": 9.0}]}]
    assert [w.w for w in cue_lib.clip_words(segs, 1.0, 8.0)] == ["внутри"]


def test_accent_prefers_lexicon_then_longest():
    lex = {"funny": Lexicon.parse("ору\nржака*")}
    cues = [Cue(id="a", start=0, end=1, words=words(("ну", 0, 0.2), ("ржака", 0.2, 0.5), ("полнейшая", 0.5, 0.9))),
            Cue(id="b", start=1, end=2, words=words(("это", 1, 1.2), ("невероятно", 1.2, 1.8))),
            Cue(id="c", start=2, end=3, words=words(("да", 2, 2.5)))]
    cue_lib.mark_accents(cues, lex)
    assert [w.w for c in cues for w in c.words if w.accent] == ["ржака", "невероятно"]


def test_regroup_keeps_text_timing_and_accents():
    style = style_lib.get_style("classic").model_copy(update={"words_per_line": 2})
    cues = [Cue(id="x", start=0, end=2, words=words(("один", 0, 0.4), ("два", 0.4, 0.8), ("три", 0.8, 1.2)))]
    cues[0].words[2].accent = True
    out = cue_lib.regroup(cues, style, 1080, 1920, {}, clip_end=5)
    assert [[w.w for w in c.words] for c in out] == [["один", "два"], ["три"]]
    assert out[1].words[0].accent and out[1].words[0].s == 0.8


# --- styles / fonts ----------------------------------------------------------------


def test_twelve_styles_with_bundled_fonts():
    styles = style_lib.list_styles()
    assert len(styles) == 12
    assert {s.name for s in styles} >= {"Классика", "Караоке", "Неон", "Плашка", "КАПС", "Рукописный", "Обводка"}
    fonts = {f.name.lower() for f in style_lib.list_fonts()}
    for s in styles:  # every style's font is bundled (full name or family + Bold)
        assert s.font.lower() in fonts or f"{s.font} bold".lower() in fonts, s.font


def test_overrides_apply():
    s = style_lib.effective_style("classic", style_lib.StyleOverrides(size=9, uppercase=True))
    assert s.size == 9 and s.uppercase and s.font == "Inter ExtraBold"


# --- ASS -------------------------------------------------------------------------


def test_ass_basics():
    assert ass_color("#FACC15") == "&H0015CCFA"
    assert ass_time(3725.456) == "1:02:05.46"
    style = style_lib.get_style("classic")
    cues = [Cue(id="a", start=10, end=11.5, words=words(("Привет", 10, 10.5), ("{мир}", 10.5, 11)))]
    cues[0].words[0].accent = True
    text = build_ass(cues, style, OverlayBox(x=10, y=50, w=80, h=10), 1080, 1920, TimeMap.build(10, 20))
    assert "PlayResX: 1080" in text and "PlayResY: 1920" in text
    assert "Inter ExtraBold" in text
    assert "\\pos(540,1056)" in text  # centre of the box: x 10+40 %, y 50+5 %
    dialogue = [l for l in text.splitlines() if l.startswith("Dialogue")]
    assert len(dialogue) == 1 and dialogue[0].startswith("Dialogue: 0,0:00:00.00,0:00:01.50")
    assert "(мир)" in dialogue[0]  # braces never reach libass as tags
    assert "\\c&H15CCFA&" in dialogue[0]  # accent colour


def test_ass_animations_and_cuts():
    cue = Cue(id="a", start=0, end=3, words=words(("раз", 0, 0.5), ("два", 1.0, 1.5), ("три", 2.0, 2.5)))
    tm = TimeMap.build(0, 10, [TimeRange(start=1.2, end=1.8)])
    karaoke = build_ass([cue], style_lib.get_style("karaoke"), None, 1080, 1920, tm)
    assert "\\kf" in karaoke
    word = build_ass([cue], style_lib.get_style("meme"), None, 1080, 1920, tm)
    lines = [l for l in word.splitlines() if l.startswith("Dialogue")]
    assert "\\alpha&HFF&" in lines[0] and "\\alpha&HFF&" not in lines[-1]  # words appear one by one
    # the "два" state spans the cut: it is split, and output times skip the removed 0.6 s
    assert lines[-1].split(",")[2] == ass_time(3 - 0.6)
    highlight = build_ass([cue], style_lib.get_style("caps"), None, 1080, 1920, TimeMap.build(0, 10))
    assert "РАЗ" in highlight  # uppercase style


# --- rendering ---------------------------------------------------------------------


def _frame(path: Path, w: int, h: int) -> np.ndarray:
    out = subprocess.run([find_tool("ffmpeg"), "-v", "error", "-i", str(path), "-f", "rawvideo", "-pix_fmt", "gray", "-"],
                         capture_output=True, check=True, creationflags=NO_WINDOW).stdout
    return np.frombuffer(out, dtype=np.uint8).reshape(h, w)


@pytest.fixture
def plain_video(tmp_path):
    if find_tool("ffmpeg") is None:
        pytest.skip("ffmpeg not installed")
    v = tmp_path / "v.mp4"
    subprocess.run([find_tool("ffmpeg"), "-v", "error", "-f", "lavfi", "-i", "color=c=0x404040:s=640x360:r=10", "-t", "6",
                    "-c:v", "libx264", "-pix_fmt", "yuv420p", str(v)], check=True, creationflags=NO_WINDOW)
    return v


def _render_text(video: Path, folder: Path, text: str, name: str) -> np.ndarray:
    style = style_lib.get_style("classic")
    cue = Cue(id="a", start=0, end=6, words=words(*[(w, 0, 6) for w in text.split()]))
    ass = folder / f"{name}.ass"
    ass.write_text(build_ass([cue], style, OverlayBox(x=5, y=40, w=90, h=20), 540, 960, TimeMap.build(0, 6)), encoding="utf-8")
    spec = RenderSpec(video=video, start=0, end=6, src_w=640, src_h=360, out_w=540, out_h=960, layout=LayoutKind.clean,
                      clip=ClipComposition(fill="fit"), subtitles=ass, fonts_dir=style_lib.fonts_dir())
    dst = folder / f"{name}.png"
    render_preview(spec, 2.0, dst, threading.Event())
    return _frame(dst, 540, 960)


def test_render_burns_cyrillic_subtitles(plain_video, tmp_path):
    folder = tmp_path / "проекты x"  # space + Cyrillic in the path (the default projects folder is «проекты»)
    folder.mkdir()
    a = _render_text(plain_video, folder, "ЖУК ЖУК", "a")
    b = _render_text(plain_video, folder, "ШИЛО ШИЛО", "b")
    band = slice(384, 576)  # the subtitle box: y 40..60 % of 960
    assert (a[band] > 200).sum() > 500  # white text in the box
    assert (a[:300] > 200).sum() == 0  # nothing outside
    assert np.abs(a[band].astype(int) - b[band].astype(int)).sum() > 10000  # real glyphs, not identical tofu boxes


def test_filter_path_escaping():
    assert filter_path(Path("C:/Users/a b/x.ass")) == "'C\\:/Users/a b/x.ass'"


def test_render_clip_with_cut_banner_range_and_subtitles(plain_video, tmp_path):
    banner = tmp_path / "b.png"
    subprocess.run([find_tool("ffmpeg"), "-v", "error", "-f", "lavfi", "-i", "color=c=red:s=200x100", "-frames:v", "1", str(banner)],
                   check=True, creationflags=NO_WINDOW)
    style = style_lib.get_style("classic")
    tm = TimeMap.build(0, 6, [TimeRange(start=2, end=4)])
    cue = Cue(id="a", start=0, end=6, words=words(("ТЕСТ", 0, 6)))
    ass = tmp_path / "c.ass"
    ass.write_text(build_ass([cue], style, OverlayBox(x=5, y=40, w=90, h=20), 540, 960, tm), encoding="utf-8")
    spec = RenderSpec(video=plain_video, start=0, end=6, src_w=640, src_h=360, out_w=540, out_h=960, layout=LayoutKind.clean,
                      clip=ClipComposition(fill="fit"), subtitles=ass, fonts_dir=style_lib.fonts_dir(),
                      segments=tm.relative(0), banner=banner, banner_box=OverlayBox(x=10, y=5, w=40), banner_range=(0, 1.0),
                      has_audio=False)
    from streamcut_engine.composition.render import render_clip

    out = render_clip(spec, tmp_path / "out.mp4", threading.Event())
    dur = float(subprocess.run([find_tool("ffprobe"), "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(out)],
                               capture_output=True, text=True, creationflags=NO_WINDOW).stdout)
    assert dur == pytest.approx(4.0, abs=0.25)  # 6 s minus the 2 s cut

    def red_at(t: float) -> int:
        raw = subprocess.run([find_tool("ffmpeg"), "-v", "error", "-ss", str(t), "-i", str(out), "-frames:v", "1", "-f", "rawvideo",
                              "-pix_fmt", "rgb24", "-"], capture_output=True, check=True, creationflags=NO_WINDOW).stdout
        px = np.frombuffer(raw, dtype=np.uint8).reshape(960, 540, 3)[48:120, 54:270].astype(int)
        return int(((px[..., 0] > 180) & (px[..., 1] < 80)).sum())

    assert red_at(0.5) > 1000  # banner visible inside its range
    assert red_at(3.0) == 0  # and gone after it
