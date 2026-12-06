import pytest

from streamcut_engine.schemas import Cue, OverlayBox, SubWord, TimeRange
from streamcut_engine.subtitles import emoji as emoji_lib
from streamcut_engine.subtitles import styles as style_lib
from streamcut_engine.subtitles.timemap import TimeMap

from .test_analysis_pipeline import cfg_dir  # noqa: F401
from .test_composition_api import comp  # noqa: F401
from .test_editor_api import _pixels


def cue(text: str, start: float, emoji: str | None = None) -> Cue:
    words = text.split()
    return Cue(id=f"c{start}", start=start, end=start + 0.3 * len(words), emoji=emoji,
               words=[SubWord(w=w, s=start + 0.3 * i, e=start + 0.3 * i + 0.25) for i, w in enumerate(words)])


def test_dictionary_images_and_licence():
    assert (emoji_lib.emoji_dir() / "LICENSE.txt").read_text(encoding="utf-8").startswith("Twemoji graphics")
    assert len(emoji_lib.available()) == len({r.emoji for r in emoji_lib.rules()}), "every emoji has its PNG"
    assert emoji_lib.file_of("❤️") == "2764.png" and emoji_lib.file_of("\U0001f602") == "1f602.png"


def test_match_by_meaning_and_category():
    assert emoji_lib.match(cue("это было так смешно", 0), "funny") == "\U0001f602"
    assert emoji_lib.match(cue("we won the game", 0), None) == "\U0001f3c6", "the first matching word wins"
    assert emoji_lib.match(cue("ну сука опять", 0), "funny") is None, "rage-only rule"
    assert emoji_lib.match(cue("ну сука опять", 0), "rage") == "\U0001f92c"
    assert emoji_lib.match(cue("просто текст", 0), None) is None


def test_assign_limits_and_keeps_user_choice():
    cues = [cue("смешно", 0), cue("ахаха смешно", 1), cue("ору", 3), cue("огонь", 6, ""), cue("просто", 9, "\U0001f525")]
    out = emoji_lib.assign(cues, "funny")
    assert [c.emoji for c in out] == ["\U0001f602", "", "\U0001f602", "", "\U0001f525"]


def test_placement_above_one_or_two_lines_and_across_cuts():
    style = style_lib.get_style("classic")
    box = OverlayBox(x=8, y=52, w=84, h=9)
    tmap = TimeMap.build(0, 10, [TimeRange(start=1.0, end=1.5)])
    one = emoji_lib.place([cue("ну это смешно же", 0.5, "\U0001f602")], style, box, 1080, 1920, tmap)  # 0.5-1.7 s
    assert len(one) == 2, "a cut inside the phrase splits the emoji event"
    assert (one[0].start, one[0].end, one[1].start) == pytest.approx((0.5, 1.0, 1.0))
    p = one[0]
    assert p.x == 540 and p.y < 0.52 * 1920 + 0.045 * 1920 - style.size / 100 * 1920 / 2, "above the phrase"
    two_style = style.model_copy(update={"max_lines": 2, "words_per_line": 2})
    two = emoji_lib.place([cue("это было очень смешно", 3, "\U0001f602")], two_style, box, 1080, 1920, TimeMap.build(0, 10))
    assert two[0].y < p.y, "a two-line phrase pushes the emoji up"
    ev = emoji_lib.events(one, 1080, 1920)[0]
    assert ev.file == "1f602.png" and ev.x == pytest.approx(50) and ev.size == pytest.approx(p.size / 1920 * 100, abs=0.01)


def test_emoji_in_view_and_burned_into_the_frame(comp):  # noqa: F811
    c, pid, mid, _ = comp
    assert c.get("/emoji").json() and c.get("/emoji/1f602.png").status_code == 200
    assert c.get("/emoji/..%2Fsecret.png").status_code == 404
    v = c.get(f"/projects/{pid}/clips/{mid}/edit").json()
    assert v["edit"]["emoji_auto"] is False and v["emoji_events"] == []
    cues = v["cues"]
    cues[0]["emoji"] = "\U0001f602"
    r = c.put(f"/projects/{pid}/clips/{mid}/edit", json={"edit": {"cues": cues, "emoji_auto": True}}).json()
    assert r["cues"][0]["emoji"] == "\U0001f602", "the choice survives the save"
    ev = r["emoji_events"][0]
    assert ev["file"] == "1f602.png" and ev["start"] == pytest.approx(cues[0]["start"] - r["start"], abs=0.01)

    t = (ev["start"] + ev["end"]) / 2

    def yellow_at(subtitles: bool) -> bool:
        img = _pixels(c.get(f"/projects/{pid}/clips/{mid}/preview", params={"t": t, "subtitles": subtitles}).content)
        h, w = img.shape[:2]
        cx, cy, half = int(ev["x"] / 100 * w), int(ev["y"] / 100 * h), max(2, int(ev["size"] / 100 * h / 4))
        patch = img[cy - half: cy + half, cx - half: cx + half].reshape(-1, 3).astype(int)
        return bool(((patch[:, 0] > 200) & (patch[:, 1] > 150) & (patch[:, 2] < 100)).mean() > 0.3)

    assert yellow_at(True), "ffmpeg draws the emoji where the editor shows it"
    assert not yellow_at(False), "without burned subtitles the editor draws it (HTML)"


def test_render_with_emoji(comp, projects_dir):  # noqa: F811
    from pathlib import Path

    from streamcut_engine.projects import ProjectStore

    from .conftest import TOKEN
    from .test_analysis_pipeline import wait_task
    from .test_editor_api import duration

    c, pid, mid, _ = comp
    v = c.get(f"/projects/{pid}/clips/{mid}/edit").json()
    cues = v["cues"]
    for i, cu in enumerate(cues[:3]):
        cu["emoji"] = emoji_lib.available()[i].emoji
    s = v["start"]
    r = c.put(f"/projects/{pid}/clips/{mid}/edit",
              json={"edit": {"cues": cues, "emoji_auto": True, "cuts": [{"start": s + 2, "end": s + 3}]}}).json()
    assert len(r["emoji_events"]) >= 3
    with c.websocket_connect(f"/ws?token={TOKEN}") as ws:
        ws.receive_text()
        task = c.post(f"/projects/{pid}/clips/{mid}/render").json()
        assert wait_task(ws, task["id"])[-1]["status"] == "done"
    out = Path(ProjectStore(projects_dir).load(pid).dir) / "renders" / f"{mid}.mp4"
    assert duration(out) == pytest.approx(r["duration"], abs=0.25), "looped emoji inputs never make the clip longer"
