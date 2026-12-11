"""Fast mode: audio first, the video in pieces around the clips (yt-dlp faked by local ffmpeg cuts)."""

import json
import shutil
import subprocess
import threading
from pathlib import Path

import numpy as np
import pytest
from fastapi.testclient import TestClient

from streamcut_engine.composition.render import render_preview
from streamcut_engine.errors import EngineError
from streamcut_engine.main import create_app
from streamcut_engine.media.tools import NO_WINDOW, find_tool
from streamcut_engine.projects import ProjectStore
from streamcut_engine.schemas import LinkInfo, LinkKind, Platform, QualityOption, SourceKind, VideoSection
from streamcut_engine.source import sections, ytdlp
from streamcut_engine.source.sections import covering, match_offset, merge_ranges, missing

from .analysis_fakes import SR, FakeTranscriber, fake_engines, speechy, tone
from .conftest import TOKEN
from .test_analysis_pipeline import cfg_dir, make_ready_project  # noqa: F401
from .test_composition_api import FakeFaces

TERMINAL = ("done", "failed", "cancelled")
KEYFRAME_EARLY_S = 1.3  # the fake "yt-dlp" starts each piece this much before the asked second


def ff(args):
    subprocess.run([find_tool("ffmpeg"), "-nostdin", "-loglevel", "error", "-y", *args], check=True,
                   creationflags=NO_WINDOW)


def wait_kind(ws, kind):
    """The last update of the first task of this kind that finishes."""
    while True:
        msg = json.loads(ws.receive_text())
        if msg["type"] == "task" and msg["task"]["kind"] == kind and msg["task"]["status"] in TERMINAL:
            return msg["task"]


# --- pure helpers ---------------------------------------------------------------------


def test_merge_ranges_pads_clamps_and_joins():
    assert merge_ranges([(100, 130)], duration=1000) == [(90.0, 140.0)]
    assert merge_ranges([(5, 20)], duration=25) == [(0.0, 25.0)]
    # 140 -> 165 is a 25 s gap after padding: one piece; 400 stays apart
    assert merge_ranges([(400, 420), (175, 190), (100, 130)], duration=1000) == [(90.0, 200.0), (390.0, 430.0)]
    assert merge_ranges([(10, 10)]) == []


def test_covering_and_missing():
    secs = [VideoSection(file="a.mp4", start=88.7, end=140.2), VideoSection(file="b.mp4", start=300, end=360)]
    assert covering(secs, 100, 130).file == "a.mp4"
    assert covering(secs, 100, 150) is None
    assert missing(secs, [(100, 130), (310, 350), (500, 520)]) == [(500, 520)]


def test_match_offset_finds_the_exact_sample():
    rng = np.random.default_rng(3)
    ref = rng.standard_normal(40 * SR).astype(np.float32)
    lag = 13 * SR + 1234
    found = match_offset(ref[lag : lag + 10 * SR] * 0.5, ref)  # quieter copy: still a perfect match
    assert found is not None and found[0] == lag and found[1] > 0.99
    assert match_offset(np.zeros(SR, np.float32), ref) is None  # silence matches nothing


# --- composition / export on pieces ---------------------------------------------------


@pytest.fixture
def fast(projects_dir, cfg_dir, tmp_path, monkeypatch):  # noqa: F811
    """An analysed project turned into a fast-mode link project: no full video, pieces cut on demand."""
    if find_tool("ffmpeg") is None:
        pytest.skip("ffmpeg not installed")
    monkeypatch.setenv("STREAMCUT_ASSETS_DIR", str(tmp_path / "assets"))
    rng = np.random.default_rng(5)  # noise, not a tone: the audio match needs something distinctive
    audio = np.concatenate([speechy(60), tone(3, amp=0.9), speechy(57)])
    audio = (audio + 0.05 * rng.standard_normal(len(audio))).astype(np.float32)
    chat = {"comments": [{"t": 59 + i * 0.1, "user": "u", "text": "KEKW", "emotes": ["KEKW"]} for i in range(80)]}
    pid = make_ready_project(projects_dir, audio, chat)
    store = ProjectStore(projects_dir)
    p = store.load(pid)
    remote = tmp_path / "remote.mp4"  # what the platform would serve
    ff(["-f", "lavfi", "-i", "testsrc=size=640x360:rate=10", "-i", str(Path(p.dir) / "audio.wav"),
        "-t", "120", "-c:v", "libx264", "-pix_fmt", "yuv420p", "-g", "10", "-c:a", "aac", "-shortest", str(remote)])
    p.source.kind, p.source.url, p.source.quality_id = SourceKind.url, "https://www.youtube.com/watch?v=x", "q"
    p.source.fast_mode = True
    p.metadata.duration_s, p.metadata.width, p.metadata.height, p.metadata.fps = 120, 640, 360, 10
    store.save(p)

    calls = []

    def fake_section(url, quality_id, out_dir, stem, start, end, ffmpeg_path, cancel, on_progress):
        calls.append((start, end))
        dst = out_dir / f"{stem}.mp4"
        a = max(0.0, start - KEYFRAME_EARLY_S)
        ff(["-ss", f"{a:.3f}", "-i", str(remote), "-t", f"{end - a:.3f}", "-c:v", "libx264", "-pix_fmt", "yuv420p",
            "-c:a", "aac", str(dst)])
        on_progress(1.0, None, "download")
        return dst

    def fake_preview(url, out_dir, ffmpeg_path, cancel, on_progress):  # the engine resumes it on start
        dst = out_dir / "preview.mp4"
        ff(["-i", str(remote), "-vf", "scale=-2:180", "-c:v", "libx264", "-c:a", "aac", str(dst)])
        return dst

    monkeypatch.setattr(ytdlp, "download_section", fake_section)
    monkeypatch.setattr(ytdlp, "download_preview", fake_preview)
    app = create_app(token=TOKEN, projects_dir=projects_dir, analysis_engines=lambda: fake_engines(FakeTranscriber()),
                     face_detector=FakeFaces)
    with TestClient(app, headers={"X-Engine-Token": TOKEN}) as c, c.websocket_connect(f"/ws?token={TOKEN}") as ws:
        ws.receive_text()
        task = c.post(f"/projects/{pid}/analysis", json={}).json()  # no video needed for the analysis
        assert task["ref"] == pid
        assert wait_kind(ws, "analysis")["status"] == "done"
        moment = c.get(f"/projects/{pid}/moments").json()["moments"][0]
        yield c, ws, pid, moment, remote, calls


def test_clip_waits_for_its_piece_then_renders_the_same_frames(fast):
    c, ws, pid, moment, remote, calls = fast
    mid = moment["id"]
    r = c.get(f"/projects/{pid}/clips/{mid}/composition")
    assert r.status_code == 409 and r.json()["code"] == "section_pending"
    done = wait_kind(ws, "sections")
    assert done["status"] == "done" and done["ref"] == f"video:{pid}"

    p = c.get(f"/projects/{pid}").json()
    [sec] = p["sections"]
    asked = max(0.0, moment["start"] - sections.PAD_S)
    assert calls == [(pytest.approx(asked, abs=0.01), pytest.approx(moment["end"] + sections.PAD_S, abs=0.01))]
    # the piece really starts on the "keyframe" 1.3 s early: measured by the audio, not trusted
    assert sec["start"] == pytest.approx(asked - KEYFRAME_EARLY_S, abs=0.03)
    assert sec["start"] <= moment["start"] and sec["end"] >= moment["end"]

    view = c.get(f"/projects/{pid}/clips/{mid}/composition")
    assert view.status_code == 200, view.text
    frame = c.get(f"/projects/{pid}/clips/{mid}/source-frame?t=1")
    assert frame.status_code == 200, frame.text

    # the export spec reads the piece, shifted by its start; a frame matches the one from the full video
    composition = c.app.state.composition
    from streamcut_engine.schemas import ClipCompositionView

    v = ClipCompositionView.model_validate(view.json())
    piece_spec = composition.spec_for_render(pid, v, threading.Event())
    assert piece_spec.video.name == Path(sec["file"]).name
    assert piece_spec.start == pytest.approx(moment["start"] - sec["start"], abs=1e-6)

    store = ProjectStore(Path(p["dir"]).parent)
    full = store.load(pid)
    full.paths.video = str(remote)
    store.save(full)
    full_spec = composition.spec_for_render(pid, v, threading.Event())
    assert full_spec.video == remote and full_spec.start == pytest.approx(moment["start"])

    out = Path(p["dir"]) / "cmp"
    out.mkdir()
    a, b = out / "piece.png", out / "full.png"
    render_preview(piece_spec, 2.0, a, threading.Event(), False, False)
    render_preview(full_spec, 2.0, b, threading.Event(), False, False)
    assert _frame_diff(a, b) < 2.0  # same frame (only codec noise), a 1-frame slip would be far larger


def _frame_diff(a: Path, b: Path) -> float:
    def raw(path: Path) -> np.ndarray:
        out = subprocess.run([find_tool("ffmpeg"), "-nostdin", "-loglevel", "error", "-i", str(path), "-vf",
                              "scale=270:480", "-f", "rawvideo", "-pix_fmt", "gray", "-"],
                             capture_output=True, check=True, creationflags=NO_WINDOW).stdout
        return np.frombuffer(out, np.uint8).astype(np.float32)
    return float(np.mean(np.abs(raw(a) - raw(b))))


def test_selecting_a_moment_prefetches_and_export_waits(fast):
    c, ws, pid, moment, _remote, calls = fast
    assert c.patch(f"/projects/{pid}/moments/{moment['id']}", json={"selected": True}).status_code == 200
    assert wait_kind(ws, "sections")["status"] == "done"
    assert len(calls) == 1
    c.get(f"/projects/{pid}/clips/{moment['id']}/composition")  # covered now: nothing new is fetched
    st = c.post(f"/projects/{pid}/export", json={}).json()
    assert st["jobs"]
    assert wait_kind(ws, "export")["status"] == "done"
    assert len(calls) == 1
    job = c.get(f"/projects/{pid}/export").json()["jobs"][0]
    assert job["status"] == "done" and Path(job["file"]).is_file()


def test_full_video_leaves_fast_mode(fast, monkeypatch):
    c, ws, pid, moment, remote, calls = fast
    c.patch(f"/projects/{pid}/moments/{moment['id']}", json={"selected": True})
    wait_kind(ws, "sections")

    def fake_download(url, quality_id, out_dir, ffmpeg_path, expected, cancel, on_progress):
        dst = out_dir / "source.mp4"
        shutil.copy(remote, dst)
        return dst

    monkeypatch.setattr(ytdlp, "download", fake_download)
    task = c.post(f"/projects/{pid}/full-video").json()
    assert task["kind"] == "full_video" and task["ref"] == f"video:{pid}"
    assert wait_kind(ws, "full_video")["status"] == "done"
    p = c.get(f"/projects/{pid}").json()
    assert p["paths"]["video"] == "source.mp4" and not p["source"]["fast_mode"] and p["sections"] == []
    assert not any((Path(p["dir"]) / "sections").glob("*.mp4"))
    assert c.get(f"/projects/{pid}/clips/{moment['id']}/composition").status_code == 200


# --- the fast download itself ---------------------------------------------------------


@pytest.fixture
def link(monkeypatch):
    def probe(url, match):
        return LinkInfo(url=url, platform=Platform.youtube, kind=LinkKind.video, video_id=match.video_id,
                        title="VOD", duration_s=3.0,
                        qualities=[QualityOption(id="137+140", label="1080p", height=1080, size_bytes=10**6)])

    monkeypatch.setattr(ytdlp, "probe_url", probe)
    return "https://www.youtube.com/watch?v=dQw4w9WgXcQ"


def test_fast_download_audio_first_then_preview(client, sample_video, link, monkeypatch):
    def fake_audio(url, out_dir, ffmpeg_path, expected, cancel, on_progress):
        dst = out_dir / "audio-src.m4a"
        ff(["-i", str(sample_video), "-vn", "-c:a", "copy", str(dst)])
        return dst

    def fake_preview(url, out_dir, ffmpeg_path, cancel, on_progress):
        dst = out_dir / "preview.mp4"
        shutil.copy(sample_video, dst)
        return dst

    def no_full(*_a, **_k):
        raise AssertionError("fast mode must not download the full video")

    monkeypatch.setattr(ytdlp, "download_audio", fake_audio)
    monkeypatch.setattr(ytdlp, "download_preview", fake_preview)
    monkeypatch.setattr(ytdlp, "download", no_full)
    with client.websocket_connect(f"/ws?token={TOKEN}") as ws:
        ws.receive_text()
        body = client.post("/projects/from-url", json={"url": link, "quality_id": "137+140", "fast_mode": True}).json()
        pid = body["project"]["id"]
        assert body["project"]["source"]["fast_mode"] is True
        assert wait_kind(ws, "download")["status"] == "done"
        p = client.get(f"/projects/{pid}").json()
        assert p["status"] == "ready" and p["paths"]["audio"] == "audio.wav" and p["paths"]["video"] is None
        assert not list((Path(p["dir"])).glob("audio-src.*"))  # only the WAV is kept
        preview = wait_kind(ws, "preview_video")
        assert preview["status"] == "done" and preview["ref"] == f"video:{pid}"
    p = client.get(f"/projects/{pid}").json()
    assert p["paths"]["preview"] == "preview.mp4" and p["paths"]["poster"] == "cache/poster.jpg"


def test_no_audio_only_stream_falls_back_to_the_full_download(client, sample_video, link, monkeypatch):
    def no_audio(*_a, **_k):
        raise EngineError("quality_unavailable", "Requested format is not available", 400)

    def fake_download(url, quality_id, out_dir, ffmpeg_path, expected, cancel, on_progress):
        dst = out_dir / "source.mp4"
        shutil.copy(sample_video, dst)
        return dst

    monkeypatch.setattr(ytdlp, "download_audio", no_audio)
    monkeypatch.setattr(ytdlp, "download", fake_download)
    with client.websocket_connect(f"/ws?token={TOKEN}") as ws:
        ws.receive_text()
        pid = client.post("/projects/from-url", json={"url": link, "quality_id": "137+140", "fast_mode": True}).json()["project"]["id"]
        assert wait_kind(ws, "download")["status"] == "done"
    p = client.get(f"/projects/{pid}").json()
    assert p["status"] == "ready" and p["paths"]["video"] == "source.mp4" and p["paths"]["audio"] == "audio.wav"
    assert p["source"]["fast_mode"] is False and p["source"]["fast_fallback"] is True


def test_fast_mode_waits_for_the_chat_as_its_own_stage(client, sample_video, monkeypatch):
    """After the audio the task shows "chat" with the message count (it used to sit at "audio 97 %")."""
    from streamcut_engine.source import chat

    def probe(url, match):
        return LinkInfo(url=url, platform=Platform.twitch, kind=LinkKind.video, video_id=match.video_id,
                        title="VOD", duration_s=3.0, has_chat=True,
                        qualities=[QualityOption(id="720p60", label="720p", height=720, size_bytes=10**6)])

    monkeypatch.setattr(ytdlp, "probe_url", probe)
    monkeypatch.setattr(chat, "has_chat", lambda *_a, **_k: True)
    audio_done = threading.Event()

    def fake_audio(url, out_dir, ffmpeg_path, expected, cancel, on_progress):
        dst = out_dir / "audio-src.m4a"
        ff(["-i", str(sample_video), "-vn", "-c:a", "copy", str(dst)])
        return dst

    def fake_chat(video_id, dst, duration_s, cancel, on_progress=None):
        for i in range(1, 5):
            if i == 2:
                audio_done.wait(10)
            on_progress(i / 5, i * 1000)
            cancel.wait(0.3)
        dst.write_text(json.dumps({"platform": "twitch", "video_id": video_id, "comments": []}), encoding="utf-8")
        return dst

    monkeypatch.setattr(ytdlp, "download_audio", fake_audio)
    monkeypatch.setattr(ytdlp, "download_preview", lambda *a, **k: (_ for _ in ()).throw(EngineError("x", "no", 400)))
    monkeypatch.setattr(chat, "download_chat", fake_chat)
    chat_updates = []
    with client.websocket_connect(f"/ws?token={TOKEN}") as ws:
        ws.receive_text()
        body = client.post("/projects/from-url", json={"url": "https://www.twitch.tv/videos/123456789",
                                                       "quality_id": "720p60", "fast_mode": True}).json()
        pid = body["project"]["id"]
        while True:
            msg = json.loads(ws.receive_text())
            if msg["type"] != "task" or msg["task"]["kind"] != "download":
                continue
            task = msg["task"]
            if task["stage"] == "audio" or task["stage"] == "chat":
                audio_done.set()
            if task["stage"] == "chat" and task["status"] == "running":
                chat_updates.append((task["progress"], task["count"]))
            if task["status"] in TERMINAL:
                break
    assert task["status"] == "done"
    assert chat_updates and all(0.97 <= p < 1.0 for p, _ in chat_updates)
    assert max(n for _, n in chat_updates) >= 2000
    p = client.get(f"/projects/{pid}").json()
    assert p["paths"]["chat"] == "chat.json"
