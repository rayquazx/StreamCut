import subprocess
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

from streamcut_engine.composition.render import MusicInput, music_parts
from streamcut_engine.editor import music
from streamcut_engine.media.tools import NO_WINDOW, find_tool
from streamcut_engine.projects import ProjectStore
from streamcut_engine.schemas import Cue, SubWord, TimeRange
from streamcut_engine.subtitles.timemap import TimeMap

from .conftest import TOKEN
from .test_analysis_pipeline import cfg_dir, wait_task  # noqa: F401
from .test_composition_api import comp  # noqa: F401
from .test_editor_api import duration


def cue(*words: tuple[float, float]) -> Cue:
    return Cue(id="c", start=words[0][0], end=words[-1][1], words=[SubWord(w="x", s=a, e=b) for a, b in words])


def test_speech_intervals_merge_pauses_and_skip_cuts():
    tmap = TimeMap.build(100, 120, [TimeRange(start=110, end=112)])
    cues = [cue((101, 101.5), (101.7, 102.2)), cue((105, 106)), cue((110.5, 111.5)), cue((113, 114))]
    assert music.speech_intervals(cues, tmap) == [(1.0, 2.2), (5.0, 6.0), (11.0, 12.0)]


def test_envelope_matches_gain_and_ffmpeg_expression_shape():
    iv = [(2.0, 3.0)]
    pts = music.envelope(iv, 6.0, -20)
    assert [(p.t, p.g) for p in pts] == [(0.0, 1.0), (1.85, 1.0), (2.0, 0.1), (3.0, 0.1), (3.4, 1.0), (6.0, 1.0)]
    assert music.gain_at(2.5, iv, -20) == pytest.approx(0.1)
    assert music.gain_at(3.2, iv, -20) == pytest.approx(0.55)
    assert music.volume_expr([], 0.3, -12) == "0.3000"
    expr = music.volume_expr(iv, 0.5, -20)
    assert expr.startswith("0.5000*(1-0.9000*min(1,clip(") and "," in expr


def test_envelope_starting_inside_speech():
    pts = music.envelope([(0.05, 1.0)], 3.0, -12)
    assert pts[0].t == 0.0 and pts[0].g < 1.0, "speech at the very start: the music starts already ducked"


def _rms_windows(parts: list[str], label: str, seconds: float) -> np.ndarray:
    graph = ";".join(parts)
    out = subprocess.run(
        [find_tool("ffmpeg"), "-v", "error", "-f", "lavfi", "-i", f"anullsrc=r=48000:cl=stereo:d={seconds}",
         "-f", "lavfi", "-i", "sine=f=440:d=20", "-filter_complex", graph, "-map", f"[{label}]",
         "-ac", "1", "-ar", "8000", "-f", "f32le", "-"],
        capture_output=True, creationflags=NO_WINDOW, check=True,
    ).stdout
    pcm = np.frombuffer(out, dtype=np.float32)
    win = 800  # 0.1 s
    n = len(pcm) // win
    return np.sqrt((pcm[: n * win].reshape(n, win) ** 2).mean(axis=1))


def test_ducking_is_applied_by_ffmpeg_like_the_preview_envelope():
    iv = [(2.0, 3.0)]
    spec = SimpleNamespace(duration=6.0, music=MusicInput(path=Path("x"), gain_expr=music.volume_expr(iv, 0.5, -20)))
    parts, label = music_parts(spec, "0:a", 1)
    assert label == "amixed"
    rms = _rms_windows(parts, label, 6.0)
    assert len(rms) == pytest.approx(60, abs=1), "the mix lasts as long as the voice"
    full, ducked, back = rms[5:15].mean(), rms[21:29].mean(), rms[40:55].mean()
    assert full / ducked == pytest.approx(10, rel=0.08), "-20 dB under speech"
    assert back == pytest.approx(full, rel=0.03), "the music comes back after the release"
    # mid-release matches the preview's gain curve
    assert rms[32] / full == pytest.approx(music.gain_at(3.25, iv, -20), abs=0.08)


def test_music_without_source_audio_is_the_whole_track():
    spec = SimpleNamespace(duration=3.0, music=MusicInput(path=Path("x"), gain_expr="0.5"))
    parts, label = music_parts(spec, None, 1)
    assert label == "mus" and len(parts) == 1


def _tone(path: Path, seconds: float = 4.0) -> Path:
    subprocess.run([find_tool("ffmpeg"), "-v", "error", "-f", "lavfi", "-i", f"sine=f=330:d={seconds}", "-c:a", "libmp3lame",
                    str(path)], check=True, creationflags=NO_WINDOW)
    return path


def test_music_upload_view_render_and_apply_all(comp, projects_dir, tmp_path):  # noqa: F811
    c, pid, mid, _ = comp
    bad = c.post(f"/projects/{pid}/music", json={"path": str(tmp_path / "x.txt")})
    assert bad.status_code == 404
    (tmp_path / "notes.txt").write_text("hi")
    assert c.post(f"/projects/{pid}/music", json={"path": str(tmp_path / "notes.txt")}).json()["code"] == "unsupported_format"
    fake = tmp_path / "fake.mp3"
    fake.write_bytes(b"not audio")
    assert c.post(f"/projects/{pid}/music", json={"path": str(fake)}).json()["code"] == "file_unreadable"

    info = c.post(f"/projects/{pid}/music", json={"path": str(_tone(tmp_path / "song.mp3"))}).json()
    assert info["asset"].startswith("music-") and info["asset"].endswith(".mp3")
    assert info["duration"] == pytest.approx(4.0, abs=0.1)
    p = ProjectStore(projects_dir).load(pid)
    assert (Path(p.dir) / "assets" / info["asset"]).is_file()
    assert c.get(f"/projects/{pid}/music-file", params={"name": info["asset"]}).json()["path"].endswith(info["asset"])
    assert c.get(f"/projects/{pid}/music-file", params={"name": "../project.json"}).status_code == 404

    before = c.get(f"/projects/{pid}/clips/{mid}/edit").json()
    assert before["music_envelope"] == [] and before["music_length"] is None
    edit = {"music": {"asset": "../../" + info["asset"], "volume": 0.4, "duck_db": -15}}
    v = c.put(f"/projects/{pid}/clips/{mid}/edit", json={"edit": edit}).json()
    assert v["edit"]["music"]["asset"] == info["asset"], "only a file name of the project's assets is kept"
    assert v["music_length"] == pytest.approx(4.0, abs=0.1)
    env = v["music_envelope"]
    assert env[0]["t"] == 0 and env[-1]["t"] == pytest.approx(v["duration"], abs=0.01)
    assert min(pt["g"] for pt in env) == pytest.approx(10 ** (-15 / 20), abs=0.01), "ducked under the transcript words"
    assert v["proxy"]["key"] == before["proxy"]["key"], "the proxy has no music: changing it needs no new proxy"

    with c.websocket_connect(f"/ws?token={TOKEN}") as ws:
        ws.receive_text()
        task = c.post(f"/projects/{pid}/clips/{mid}/render").json()
        assert wait_task(ws, task["id"])[-1]["status"] == "done"
    out = Path(p.dir) / "renders" / f"{mid}.mp4"
    assert duration(out) == pytest.approx(v["duration"], abs=0.25), "the looped music never makes the clip longer"

    others = [m["id"] for m in c.get(f"/projects/{pid}/moments").json()["moments"] if m["selected"] and m["id"] != mid]
    c.post(f"/projects/{pid}/clips/{mid}/music/apply-all")
    saved = ProjectStore(projects_dir).load(pid).clip_edits
    assert all(saved[o].music and saved[o].music.asset == info["asset"] for o in others)


def test_loudness_is_measured_on_the_mix(tmp_path):
    import threading

    from streamcut_engine.export import loudness

    video = tmp_path / "quiet.mp4"
    subprocess.run([find_tool("ffmpeg"), "-v", "error", "-f", "lavfi", "-i", "color=c=black:s=64x64:d=3", "-f", "lavfi",
                    "-i", "anullsrc=r=48000:cl=stereo:d=3", "-shortest", "-c:v", "libx264", "-c:a", "aac", str(video)],
                   check=True, creationflags=NO_WINDOW)
    song = _tone(tmp_path / "song.mp3", 2.0)
    base = dict(video=video, start=0.0, end=3.0, duration=3.0, has_audio=True, has_cuts=False, segments=None)
    target = {"integrated": -14.0, "true_peak": -1.0, "lra": 11.0}
    silent = loudness.measure(SimpleNamespace(**base, music=None), target, threading.Event())
    mixed = loudness.measure(SimpleNamespace(**base, music=MusicInput(path=song, gain_expr="0.5")), target,
                             threading.Event())
    assert silent["input_i"] < -70 < mixed["input_i"], "the looped music is part of the measured audio"
