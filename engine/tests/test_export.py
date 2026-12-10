import json
import subprocess
import threading
import time
from pathlib import Path

import pytest

from streamcut_engine.export.naming import clean, render_name, unique_path
from streamcut_engine.media import encoders
from streamcut_engine.media.tools import NO_WINDOW, find_tool
from streamcut_engine.projects import ProjectStore
from streamcut_engine.resources import governor

from .test_analysis_pipeline import cfg_dir  # noqa: F401
from .test_composition_api import comp, ff  # noqa: F401


# --- naming ----------------------------------------------------------------------


def test_names_from_template(tmp_path):
    assert clean("«Бужи, бля, Let's go!»") == "Бужи_бля_Lets_go"
    assert render_name("{номер}_{тема}", index=1, title="«Бужи, бля, Let's go!»", category="funny", project="p", ext="mp4") \
        == "01_Бужи_бля_Lets_go.mp4"
    assert render_name("{n}-{category}-{title}.mp4", index=12, title='a/b:c*?"<>|', category="rage", project="p", ext="mp4") \
        == "12-rage-a_b_c.mp4"
    assert render_name("{тема}", index=3, title="!!!", category="", project="", ext="webm") == "clip.webm"
    assert render_name("CON", index=1, title="x", category="", project="", ext="mp4") == "_CON.mp4"
    (tmp_path / "01_x.mp4").write_bytes(b"old")
    taken: set[str] = set()
    assert unique_path(tmp_path, "01_x.mp4", taken).name == "01_x (2).mp4"
    assert unique_path(tmp_path, "01_x.mp4", taken).name == "01_x (3).mp4"  # unique within the batch too


# --- helpers -----------------------------------------------------------------------


def probe(path: Path) -> dict:
    out = subprocess.run([find_tool("ffprobe"), "-v", "error", "-show_entries",
                          "stream=codec_type,codec_name,width,height,r_frame_rate:format=duration", "-of", "json", str(path)],
                         capture_output=True, text=True, creationflags=NO_WINDOW).stdout
    return json.loads(out)


def lufs(path: Path) -> float:
    err = subprocess.run([find_tool("ffmpeg"), "-hide_banner", "-nostats", "-i", str(path), "-af", "ebur128", "-f", "null", "-"],
                         capture_output=True, text=True, encoding="utf-8", errors="replace", creationflags=NO_WINDOW).stderr
    line = [x for x in err.splitlines() if x.strip().startswith("I:")][-1]
    return float(line.split()[1])


def wait_export(c, pid, timeout=120):
    deadline = time.time() + timeout
    while time.time() < deadline:
        s = c.get(f"/projects/{pid}/export").json()
        if not s["running"]:
            return s
        time.sleep(0.2)
    raise AssertionError("export did not finish")


@pytest.fixture
def exp(comp, projects_dir, tmp_path):  # noqa: F811
    """The composition project with a quiet audio track and two short selected clips (2 s each)."""
    c, pid, mid, _ = comp
    store = ProjectStore(projects_dir)
    p = store.load(pid)
    video = tmp_path / "av.mp4"  # quiet sine (about -30 LUFS) so normalisation has work to do
    ff(["-f", "lavfi", "-i", "testsrc=size=640x360:rate=30", "-f", "lavfi", "-i", "sine=frequency=330:sample_rate=48000",
        "-t", "120", "-af", "volume=0.03", "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", "-c:a", "aac",
        str(video)])
    p.paths.video = str(video)
    store.save(p)
    # the synthetic stream yields one moment: add a second one 30 s later
    scoring = Path(p.dir) / "analysis" / "scoring.json"
    data = json.loads(scoring.read_text(encoding="utf-8"))
    extra = dict(data["moments"][0], id="rage-999", title="«Второй клип»", category="rage")
    extra["start"], extra["end"], extra["peak"] = extra["start"] + 30, extra["end"] + 30, extra["peak"] + 30
    data["moments"].append(extra)
    scoring.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    moments = c.get(f"/projects/{pid}/moments").json()["moments"][:2]
    assert len(moments) == 2
    for m in moments:
        c.patch(f"/projects/{pid}/moments/{m['id']}", json={"selected": True, "start": m["start"], "end": m["start"] + 2})
    st = c.get("/settings").json()["settings"]
    c.put("/settings", json=st | {"encoder": "cpu"})
    return c, pid, [m["id"] for m in sorted(moments, key=lambda m: m["start"])]


def test_export_batch_mp4_loudness_names_report(exp):
    c, pid, ids = exp
    s = c.get(f"/projects/{pid}/export").json()
    assert [j["moment_id"] for j in s["jobs"]] == ids and all(j["status"] == "queued" for j in s["jobs"])
    started = c.post(f"/projects/{pid}/export", json={})
    assert started.status_code == 200 and started.json()["running"]
    assert c.post(f"/projects/{pid}/export", json={}).json()["code"] == "export_running"
    s = wait_export(c, pid)
    files = [Path(j["file"]) for j in s["jobs"]]
    assert all(j["status"] == "done" and j["encoder"] == "CPU" for j in s["jobs"])
    assert all(j["seconds"] > 0 and j["speed"] > 0 for j in s["jobs"])
    assert [f.name[:3] for f in files] == ["01_", "02_"] and all(f.suffix == ".mp4" and f.is_file() for f in files)
    assert not list(files[0].parent.glob("*.part*"))  # atomic: no leftovers
    info = probe(files[0])
    video = next(x for x in info["streams"] if x["codec_type"] == "video")
    assert (video["width"], video["height"], video["r_frame_rate"]) == (1080, 1920, "30/1")
    assert float(info["format"]["duration"]) == pytest.approx(2.0, abs=0.15)
    assert lufs(files[0]) == pytest.approx(-14, abs=1.0)
    assert s["jobs"][0]["loudness_lufs"] < -20  # measured source loudness
    report = json.loads((files[0].parent / "report.json").read_text(encoding="utf-8"))
    assert len(report["clips"]) == 2
    # the result survives a restart (persisted next to the project)
    assert c.get(f"/projects/{pid}/export").json()["jobs"][0]["status"] == "done"


def test_export_4k60_webm(exp):
    c, pid, ids = exp
    es = c.get(f"/projects/{pid}/export/settings").json()
    c.put(f"/projects/{pid}/export/settings", json=es | {"container": "webm", "resolution": "4k", "fps": 60, "loudnorm": False})
    c.post(f"/projects/{pid}/export", json={})
    s = wait_export(c, pid, 240)
    job = s["jobs"][0]
    assert job["status"] == "done", job
    info = probe(Path(job["file"]))
    v = next(x for x in info["streams"] if x["codec_type"] == "video")
    a = next(x for x in info["streams"] if x["codec_type"] == "audio")
    assert (v["codec_name"], v["width"], v["height"], v["r_frame_rate"], a["codec_name"]) == ("vp9", 2160, 3840, "60/1", "opus")


def test_hardware_failure_falls_back_to_cpu(exp, monkeypatch):
    c, pid, ids = exp
    broken = encoders.Encoder("h264_definitely_missing", "nvenc", "h264")
    monkeypatch.setattr(encoders, "select", lambda codec, pref, gpu="auto": broken)
    c.post(f"/projects/{pid}/export", json={})
    job = wait_export(c, pid)["jobs"][0]
    assert job["status"] == "done" and job["fell_back"] is True and job["encoder"] == "CPU"


@pytest.mark.parametrize("codec", ["h264", "hevc"])
def test_real_nvenc_export_when_available(exp, codec):
    """On a machine with a working NVIDIA encoder the export really uses it (skipped elsewhere)."""
    encoders.reset_probe_cache()
    if not encoders._probe(f"{codec}_nvenc"):
        pytest.skip("no working NVENC here")
    c, pid, ids = exp
    st = c.get("/settings").json()["settings"]
    c.put("/settings", json=st | {"encoder": "auto", "gpu": "auto"})
    es = c.get(f"/projects/{pid}/export/settings").json()
    c.put(f"/projects/{pid}/export/settings", json=es | {"preset": "custom", "codec": codec})
    c.post(f"/projects/{pid}/export", json={})
    job = wait_export(c, pid)["jobs"][0]
    assert job["status"] == "done", job
    assert job["encoder"] == "NVENC" and job["fell_back"] is False and job["speed"] > 0
    v = next(x for x in probe(Path(job["file"]))["streams"] if x["codec_type"] == "video")
    assert v["codec_name"] == codec
    report = json.loads((Path(job["file"]).parent / "report.json").read_text(encoding="utf-8"))
    clip = next(x for x in report["clips"] if x["moment_id"] == ids[0])
    assert clip["encoder"] == "NVENC" and clip["seconds"] > 0 and clip["speed"] > 0


def test_60fps_source_is_rated_down_before_the_filters(exp, tmp_path):
    """60 -> 30 fps: the rate is set right after the decoder (half the crop/scale/overlay work), and the
    file still has 30 fps, the right length and the cut applied."""
    c, pid, ids = exp
    store = ProjectStore(Path(c.get(f"/projects/{pid}").json()["dir"]).parent)
    p = store.load(pid)
    video60 = tmp_path / "v60.mp4"
    ff(["-f", "lavfi", "-i", "testsrc=size=640x360:rate=60", "-f", "lavfi", "-i", "sine=frequency=330:sample_rate=48000",
        "-t", "120", "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", "-c:a", "aac", str(video60)])
    p.paths.video, p.metadata.fps = str(video60), 60
    store.save(p)
    edit = c.get(f"/projects/{pid}/clips/{ids[0]}/edit").json()["edit"]
    start = c.get(f"/projects/{pid}/moments").json()["moments"]
    m = next(x for x in start if x["id"] == ids[0])
    c.put(f"/projects/{pid}/clips/{ids[0]}/edit", json={"edit": edit | {"cuts": [{"start": m["start"] + 0.5, "end": m["start"] + 1.0}]}}).raise_for_status()

    from streamcut_engine.composition.render import clip_args
    from streamcut_engine.schemas import ClipCompositionView

    view = ClipCompositionView.model_validate(c.get(f"/projects/{pid}/clips/{ids[0]}/composition").json())
    spec = c.app.state.composition.spec_for_render(pid, view, threading.Event())
    graph = (args := clip_args(spec, tmp_path / "x.mp4", fps=30)[0])[args.index("-filter_complex") + 1]
    assert graph.startswith("[0:v]fps=30[vrate];[vrate]split=")  # before the cut's trim and every filter
    plain = (a := clip_args(spec, tmp_path / "y.mp4")[0])[a.index("-filter_complex") + 1]
    assert "fps=" not in plain  # proxies / no fps asked: the graph is unchanged

    c.post(f"/projects/{pid}/export", json={})
    job = wait_export(c, pid)["jobs"][0]
    assert job["status"] == "done", job
    info = probe(Path(job["file"]))
    v = next(x for x in info["streams"] if x["codec_type"] == "video")
    assert v["r_frame_rate"] == "30/1"
    assert float(info["format"]["duration"]) == pytest.approx(1.5, abs=0.15)  # 2 s minus the 0.5 s cut


def test_cancel_one_clip_keeps_the_batch(exp):
    c, pid, ids = exp
    c.post(f"/projects/{pid}/export", json={})
    c.post(f"/projects/{pid}/export/{ids[1]}/cancel")  # still queued (one at a time)
    s = wait_export(c, pid)
    assert [j["status"] for j in s["jobs"]] == ["done", "cancelled"]
    # retry the cancelled one: a new run that keeps the finished clip's result
    c.post(f"/projects/{pid}/export/{ids[1]}/retry")
    s = wait_export(c, pid)
    assert [j["status"] for j in s["jobs"]] == ["done", "done"]
    assert [j["index"] for j in s["jobs"]] == [1, 2]


def test_export_cut_off_by_closing_the_app_resumes_unfinished_clips(exp):
    c, pid, ids = exp
    assert c.post(f"/projects/{pid}/export", json={}).status_code == 200
    s = wait_export(c, pid)
    first, second = (Path(j["file"]) for j in s["jobs"])
    # simulate a kill during clip 2: still "running" on disk, no final file, a half-written .part left over
    state_file = Path(c.get(f"/projects/{pid}").json()["dir"]) / "export.json"
    saved = json.loads(state_file.read_text(encoding="utf-8"))
    saved["jobs"][1].update(status="running", file=None)
    state_file.write_text(json.dumps(saved), encoding="utf-8")
    second.unlink()
    part = second.with_name(second.stem + ".part.mp4")
    part.write_bytes(b"half")
    c.app.state.export._runs.clear()  # the engine restarted: no live batch in memory

    s = c.get(f"/projects/{pid}/export").json()
    assert s["interrupted"] is True and [j["status"] for j in s["jobs"]] == ["done", "queued"]
    first_mtime = first.stat().st_mtime
    r = c.post(f"/projects/{pid}/export/resume")
    assert r.status_code == 200, r.text
    s = wait_export(c, pid)
    assert [j["status"] for j in s["jobs"]] == ["done", "done"] and not s["interrupted"]
    assert [j["index"] for j in s["jobs"]] == [1, 2]
    assert Path(s["jobs"][1]["file"]).name.startswith("02_") and not part.exists()
    assert first.stat().st_mtime == first_mtime  # the finished clip was not rendered again
    assert c.post(f"/projects/{pid}/export/resume").json()["code"] == "no_clips"


def test_pause_holds_export_until_resume(exp):
    c, pid, ids = exp
    c.post("/system/pause")
    c.post(f"/projects/{pid}/export", json={})
    time.sleep(2.5)
    s = c.get(f"/projects/{pid}/export").json()
    assert s["running"] and s["paused"] and s["jobs"][0]["status"] in ("queued", "running")
    c.post("/system/resume")
    assert wait_export(c, pid)["jobs"][0]["status"] == "done"


def test_ram_limit_waits_then_runs(exp):
    c, pid, ids = exp
    st = c.get("/settings").json()["settings"]
    c.put("/settings", json=st | {"ram_limit_gb": 1})
    governor.ram_limit_gb = 0.001  # below what the engine already uses: every heavy job waits
    c.post(f"/projects/{pid}/export", json={})
    # /system is the monitor's latest sample (every 1.5 s): poll instead of guessing one moment
    deadline = time.time() + 5
    while not c.get("/system").json()["waiting_for_memory"] and time.time() < deadline:
        time.sleep(0.2)
    assert c.get("/system").json()["waiting_for_memory"] is True
    assert c.get(f"/projects/{pid}/export").json()["jobs"][0]["status"] == "running"
    governor.ram_limit_gb = None
    assert wait_export(c, pid)["jobs"][0]["status"] == "done"


def test_disk_full_is_checked_before_start(exp, monkeypatch):
    c, pid, _ = exp
    import streamcut_engine.storage as storage

    monkeypatch.setattr(storage, "free_bytes", lambda _p: 1000)
    r = c.post(f"/projects/{pid}/export", json={})
    assert r.status_code == 507 and r.json()["code"] == "disk_full"


def test_srt_builder_times_cuts_and_lines():
    from streamcut_engine.schemas import Cue, OverlayBox, SubWord, TimeRange
    from streamcut_engine.subtitles import styles as style_lib
    from streamcut_engine.subtitles.srt import build_srt, srt_time
    from streamcut_engine.subtitles.timemap import TimeMap

    assert srt_time(3725.4567) == "01:02:05,457"

    def cue(cid, text, start):
        ws = text.split()
        return Cue(id=cid, start=start, end=start + 0.4 * len(ws),
                   words=[SubWord(w=w, s=start + 0.4 * i, e=start + 0.4 * i + 0.3) for i, w in enumerate(ws)])

    style = style_lib.get_style("caps").model_copy(update={"max_lines": 2, "words_per_line": 2})
    tmap = TimeMap.build(100, 110, [TimeRange(start=101, end=102)])
    text = build_srt([cue("a", "Привет всем ну что", 100.5), cue("b", "это был самый странный", 103)], style,
                     OverlayBox(x=8, y=52, w=84, h=9), 1080, 1920, tmap)
    blocks = text.strip().split("\n\n")
    # original case (not the style's caps); the cut 101-102 s splits the first phrase in two entries
    assert blocks[0] == "1\n00:00:00,500 --> 00:00:01,000\nПривет всем\nну что"
    assert blocks[1] == "2\n00:00:01,000 --> 00:00:01,100\nПривет всем\nну что"
    assert blocks[2] == "3\n00:00:02,000 --> 00:00:03,600\nэто был самый\nстранный", "two lines as on screen"
    assert build_srt([], style, None, 1080, 1920, tmap) == ""


def test_export_writes_srt_next_to_the_clip(exp):
    c, pid, ids = exp
    v = c.get(f"/projects/{pid}/clips/{ids[0]}/edit").json()
    s = v["start"]
    cues = [{"id": "x1", "start": s + 0.2, "end": s + 1.5,
             "words": [{"w": "Смотри", "s": s + 0.2, "e": s + 0.7}, {"w": "сюда", "s": s + 0.8, "e": s + 1.4}]}]
    c.put(f"/projects/{pid}/clips/{ids[0]}/edit", json={"edit": {"cues": cues}, "start": v["start"], "end": v["end"]})
    es = c.get(f"/projects/{pid}/export/settings").json()
    assert es["srt"] is False
    c.put(f"/projects/{pid}/export/settings", json=es | {"srt": True, "loudnorm": False})
    c.post(f"/projects/{pid}/export", json={})
    job = wait_export(c, pid)["jobs"][0]
    assert job["status"] == "done", job
    clip, srt = Path(job["file"]), Path(job["srt_file"])
    assert srt == clip.with_suffix(".srt") and srt.is_file()
    assert srt.read_text(encoding="utf-8") == "1\n00:00:00,200 --> 00:00:01,500\nСмотри сюда\n"
    assert not list(clip.parent.glob("*.part*"))
