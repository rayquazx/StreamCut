import json
import subprocess
from pathlib import Path

import pytest

from streamcut_engine.media.tools import NO_WINDOW, find_tool
from streamcut_engine.projects import ProjectStore

from .conftest import TOKEN
from .test_analysis_pipeline import cfg_dir, wait_task  # noqa: F401
from .test_composition_api import comp  # noqa: F401


def duration(path) -> float:
    out = subprocess.run([find_tool("ffprobe"), "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(path)],
                         capture_output=True, text=True, creationflags=NO_WINDOW).stdout
    return float(out.strip())


def test_edit_view_builds_phrases_from_transcript(comp):  # noqa: F811
    c, pid, mid, _ = comp
    v = c.get(f"/projects/{pid}/clips/{mid}/edit").json()
    assert v["has_transcript"] and v["cues"], "phrases come from the transcript words"
    assert v["style"]["id"] == "classic"
    assert v["duration"] == pytest.approx(v["end"] - v["start"], abs=0.01)
    assert v["segments"] == [{"start": v["start"], "end": v["end"]}]
    assert v["proxy"]["ready"] is False and v["edit"]["cues"] is None
    for cue in v["cues"]:
        assert 1 <= len(cue["words"]) <= 3 and v["start"] <= cue["start"] < cue["end"] <= v["end"] + 0.01
    assert len(c.get("/subtitle-styles").json()) == 14
    fonts = c.get("/fonts").json()
    assert any(f["name"] == "Montserrat Black" for f in fonts)
    assert c.get(f"/fonts/{fonts[0]['file']}").status_code == 200
    assert c.get("/fonts/..%2Fsecret.txt").status_code == 404


def test_put_style_cuts_banner_and_persist(comp, projects_dir):  # noqa: F811
    c, pid, mid, _ = comp
    v = c.get(f"/projects/{pid}/clips/{mid}/edit").json()
    s = v["start"]
    edit = {"style_id": "karaoke", "style": {"uppercase": True}, "cuts": [{"start": s + 4, "end": s + 6}, {"start": s + 5, "end": s + 7}],
            "banner_range": {"start": s + 1, "end": s + 3}, "cues": v["cues"]}
    edit["cues"][0]["words"][0]["w"] = "ИСПРАВЛЕНО"
    r = c.put(f"/projects/{pid}/clips/{mid}/edit", json={"edit": edit})
    assert r.status_code == 200, r.text
    v2 = r.json()
    assert v2["edit"]["cuts"] == [{"start": s + 4, "end": s + 7}]  # merged
    assert v2["duration"] == pytest.approx(v["duration"] - 3, abs=0.01)
    assert len(v2["segments"]) == 2
    assert v2["style"]["animation"] == "karaoke" and v2["style"]["uppercase"] is True
    ass = c.get(f"/projects/{pid}/clips/{mid}/subtitles.ass").text
    assert "ИСПРАВЛЕНО" in ass and "\\kf" in ass
    # saved in project.json (the app reopens with all edits)
    saved = ProjectStore(projects_dir).load(pid).clip_edits[mid]
    assert saved.style_id == "karaoke" and saved.cues[0].words[0].w == "ИСПРАВЛЕНО"
    # unknown style -> clear error
    bad = c.put(f"/projects/{pid}/clips/{mid}/edit", json={"edit": {"style_id": "nope"}})
    assert bad.status_code == 400 and bad.json()["code"] == "invalid_style"


def test_words_per_line_regroups_edited_phrases(comp):  # noqa: F811
    c, pid, mid, _ = comp
    v = c.get(f"/projects/{pid}/clips/{mid}/edit").json()
    words = [w["w"] for cue in v["cues"] for w in cue["words"]]
    r = c.put(f"/projects/{pid}/clips/{mid}/edit", json={"edit": {"cues": v["cues"], "style": {"words_per_line": 2}}}).json()
    assert all(len(cue["words"]) <= 2 for cue in r["cues"])
    assert [w["w"] for cue in r["cues"] for w in cue["words"]] == words


def test_trim_moves_moment_bounds(comp):  # noqa: F811
    c, pid, mid, _ = comp
    v = c.get(f"/projects/{pid}/clips/{mid}/edit").json()
    r = c.put(f"/projects/{pid}/clips/{mid}/edit", json={"edit": v["edit"], "start": v["start"] + 2}).json()
    assert r["start"] == pytest.approx(v["start"] + 2)
    m = next(m for m in c.get(f"/projects/{pid}/moments").json()["moments"] if m["id"] == mid)
    assert m["start"] == pytest.approx(v["start"] + 2) and m["edited"]


def test_proxy_and_render_apply_cuts(comp, projects_dir):  # noqa: F811
    c, pid, mid, _ = comp
    v = c.get(f"/projects/{pid}/clips/{mid}/edit").json()
    s = v["start"]
    c.put(f"/projects/{pid}/clips/{mid}/edit", json={"edit": {"cuts": [{"start": s + 2, "end": s + 5}]}})
    with c.websocket_connect(f"/ws?token={TOKEN}") as ws:
        ws.receive_text()
        started = c.post(f"/projects/{pid}/clips/{mid}/proxy").json()
        assert started["proxy"]["task_id"]
        assert wait_task(ws, started["proxy"]["task_id"])[-1]["status"] == "done"
        v2 = c.get(f"/projects/{pid}/clips/{mid}/edit").json()
        assert v2["proxy"]["ready"] is True and v2["proxy"]["key"] == started["proxy"]["key"]
        p = ProjectStore(projects_dir).load(pid)
        proxy = next((Path(p.dir) / "analysis" / "proxies").glob(f"{mid}-*.mp4"))
        assert duration(proxy) == pytest.approx(v2["duration"], abs=0.25)
        # a second request reuses the cached proxy
        assert c.post(f"/projects/{pid}/clips/{mid}/proxy").json()["proxy"]["task_id"] is None

        task = c.post(f"/projects/{pid}/clips/{mid}/render").json()
        assert wait_task(ws, task["id"])[-1]["status"] == "done"
        out = Path(p.dir) / "renders" / f"{mid}.mp4"
        assert duration(out) == pytest.approx(v2["duration"], abs=0.25)
        info = json.loads(subprocess.run(
            [find_tool("ffprobe"), "-v", "error", "-show_entries", "stream=width,height", "-of", "json", str(out)],
            capture_output=True, text=True, creationflags=NO_WINDOW).stdout)
        assert info["streams"][0] == {"width": 1080, "height": 1920}


def test_tracks_waveform_chat_and_words(comp):  # noqa: F811
    c, pid, _, _ = comp
    tr = c.get(f"/projects/{pid}/tracks", params={"start": 50, "end": 70}).json()
    assert tr["start"] == 50 and tr["end"] == 70 and tr["wave_per_s"] == 50
    wave = tr["waveform"]
    assert len(wave) == 1000 and max(wave) == 1.0
    loudest = wave.index(1.0) / 50 + 50
    assert 60 <= loudest <= 63, "the 0.9 tone at 60-63 s is the loudest part"
    assert tr["chat"] is not None and len(tr["chat"]) == 20
    assert max(tr["chat"][9:17]) > 2 * max(tr["chat"][:5] + [1.0]), "the KEKW burst at 59-67 s stands out"
    assert tr["words"] and all(50 <= w["end"] and w["start"] <= 70 for w in tr["words"])
    assert [w["start"] for w in tr["words"]] == sorted(w["start"] for w in tr["words"])
    capped = c.get(f"/projects/{pid}/tracks", params={"start": 0, "end": 5000}).json()
    assert capped["end"] == 900 and len(capped["waveform"]) == 900 * 50


def test_waveform_of_silence_is_flat(tmp_path):
    import wave as wavmod

    import numpy as np

    from streamcut_engine.editor.tracks import waveform

    path = tmp_path / "s.wav"
    with wavmod.open(str(path), "wb") as wf:
        wf.setnchannels(1), wf.setsampwidth(2), wf.setframerate(16000)
        wf.writeframes(np.zeros(16000 * 2, dtype="<i2").tobytes())
    assert waveform(path, 0, 2) == [0.0] * 100
    assert waveform(path, 5, 6) == [0.0] * 50, "past the end of the file: empty, not an error"


def test_merged_moment_opens_in_editor_as_two_parts(comp):  # noqa: F811
    c, pid, _, _ = comp
    ids = [c.post(f"/projects/{pid}/moments/manual", json={"start": s, "end": e, "category": "funny"}).json()["id"]
           for s, e in ((10, 30), (50, 70))]
    merged = c.post(f"/projects/{pid}/moments/merge", json={"ids": ids}).json()
    v = c.get(f"/projects/{pid}/clips/{merged['id']}/edit").json()
    assert v["segments"] == [{"start": 10, "end": 30}, {"start": 50, "end": 70}]
    assert v["duration"] == pytest.approx(40, abs=0.01)
    ass = c.get(f"/projects/{pid}/clips/{merged['id']}/subtitles.ass").text
    ends = [line.split(",")[2] for line in ass.splitlines() if line.startswith("Dialogue:")]
    assert ends and max(ends) <= "0:00:40.00", "the gap's phrases are cut out of the burned-in subtitles"


def _pixels(jpeg: bytes):
    """Decode a preview JPEG into an RGB array via ffmpeg (no imaging library in the engine)."""
    import numpy as np

    probe = subprocess.run([find_tool("ffprobe"), "-v", "error", "-select_streams", "v:0", "-show_entries",
                            "stream=width,height", "-of", "csv=p=0", "-i", "pipe:0"],
                           input=jpeg, capture_output=True, creationflags=NO_WINDOW).stdout.decode().strip()
    w, h = (int(v) for v in probe.split(",")[:2])
    raw = subprocess.run([find_tool("ffmpeg"), "-v", "error", "-i", "pipe:0", "-f", "rawvideo", "-pix_fmt", "rgb24",
                          "pipe:1"], input=jpeg, capture_output=True, creationflags=NO_WINDOW).stdout
    return np.frombuffer(raw, dtype=np.uint8).reshape(h, w, 3)


def test_hook_title_and_progress_bar_live_in_the_ass(comp):  # noqa: F811
    c, pid, mid, _ = comp
    batch = c.get(f"/projects/{pid}/composition").json()
    assert batch["hook_enabled"] is False and batch["progress"]["enabled"] is False
    assert "Hook,," not in c.get(f"/projects/{pid}/clips/{mid}/subtitles.ass").text
    batch.update(hook_enabled=True, hook_duration=2.5, subtitles_enabled=False,
                 progress={"enabled": True, "color": "#00FF00", "height": 3, "position": "bottom"})
    c.put(f"/projects/{pid}/composition", json=batch)
    v = c.get(f"/projects/{pid}/clips/{mid}/edit").json()
    title = c.get(f"/projects/{pid}/moments").json()["moments"][0]["title"]
    ass = c.get(f"/projects/{pid}/clips/{mid}/subtitles.ass").text
    hook = [line for line in ass.splitlines() if ",Hook," in line]
    assert len(hook) == 1 and hook[0].startswith("Dialogue: 1,0:00:00.00,0:00:02.50,Hook,")
    assert hook[0].endswith(title.replace("{", "(").replace("}", ")")), "default text = the moment's title"
    bar = [line for line in ass.splitlines() if ",Bar," in line]
    assert len(bar) == 1 and r"\t(0," in bar[0] and r"\clip(0,1862,0,1920)" in bar[0]
    assert not [line for line in ass.splitlines() if ",Default," in line and line.startswith("Dialogue")], \
        "subtitles off: hook and bar stay"

    edit = v["edit"] | {"hook_text": "Смотри до конца"}
    c.put(f"/projects/{pid}/clips/{mid}/edit", json={"edit": edit, "start": v["start"], "end": v["end"]})
    assert "Смотри до конца" in c.get(f"/projects/{pid}/clips/{mid}/subtitles.ass").text

    # libass really animates the clip: the bar is short at the start and long at the end
    def green_share(t: float) -> float:
        img = _pixels(c.get(f"/projects/{pid}/clips/{mid}/preview", params={"t": t, "subtitles": True}).content)
        row = img[-6].astype(int)
        return float(((row[:, 1] > 180) & (row[:, 0] < 90) & (row[:, 2] < 90)).mean())

    early, late = green_share(0.3), green_share(v["duration"] - 0.3)
    assert early < 0.15 and late > 0.85, (early, late)


def test_watermark_upload_render_and_library(comp):  # noqa: F811
    c, pid, mid, tmp = comp
    png = tmp / "wm.png"
    subprocess.run([find_tool("ffmpeg"), "-v", "error", "-y", "-f", "lavfi", "-i", "color=c=red@0.9:s=200x80,format=rgba",
                    "-frames:v", "1", str(png)], check=True, creationflags=NO_WINDOW)
    info = c.post(f"/projects/{pid}/watermark", json={"path": str(png)}).json()
    assert info["asset"].startswith("watermark-") and info["has_alpha"]
    assert c.get(f"/projects/{pid}/composition").json()["watermark_asset"] == info["asset"]
    assert all(b["asset"] != info["asset"] for b in c.get(f"/projects/{pid}/banners").json()), "not a banner"
    clip = c.get(f"/projects/{pid}/clips/{mid}/composition").json()["clip"]
    assert clip["watermark"] == {"enabled": True, "x": 78, "y": 14, "w": 16, "h": 0}
    clip["watermark"].update(x=0, y=0, w=50)
    c.put(f"/projects/{pid}/clips/{mid}/composition", json=clip)
    img = _pixels(c.get(f"/projects/{pid}/clips/{mid}/preview", params={"t": 1, "banner": True}).content)
    r, g, b = (int(v) for v in img[10, 10])
    assert r > 150 and g < 110 and b < 110, "the red logo is burned into the top-left corner"
    assert c.delete(f"/projects/{pid}/watermark").json()["watermark_asset"] is None


def test_presets_api_and_max_lines_regroup(comp):  # noqa: F811
    c, pid, mid, _ = comp
    v = c.get(f"/projects/{pid}/clips/{mid}/edit").json()
    words = [w["w"] for cue in v["cues"] for w in cue["words"]]
    r = c.put(f"/projects/{pid}/clips/{mid}/edit",
              json={"edit": {"cues": v["cues"], "style": {"words_per_line": 2, "max_lines": 2}}}).json()
    assert r["style"]["max_lines"] == 2 and all(len(cue["words"]) <= 4 for cue in r["cues"])
    assert [w["w"] for cue in r["cues"] for w in cue["words"]] == words, "regrouped, nothing lost"

    preset = c.post("/subtitle-presets", json={"name": "Мой", "base": "classic",
                                               "overrides": {"font": "Rubik Bold", "outline": 3}}).json()
    assert preset["user"] and preset["font"] == "Rubik Bold"
    assert any(s["id"] == preset["id"] for s in c.get("/subtitle-styles").json())
    r = c.put(f"/projects/{pid}/clips/{mid}/edit", json={"edit": {"style_id": preset["id"]}})
    assert r.status_code == 200 and r.json()["style"]["font"] == "Rubik Bold"
    left = c.delete(f"/subtitle-presets/{preset['id']}").json()
    assert all(s["id"] != preset["id"] for s in left)
    assert c.get(f"/projects/{pid}/clips/{mid}/edit").json()["style"]["id"] == "classic", "falls back to the default"
    assert c.delete("/subtitle-presets/nope").status_code == 404
