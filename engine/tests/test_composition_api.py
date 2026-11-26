import subprocess
from pathlib import Path

import numpy as np
import pytest
from fastapi.testclient import TestClient

from streamcut_engine.composition.faces import Face
from streamcut_engine.main import create_app
from streamcut_engine.media.tools import NO_WINDOW, find_tool
from streamcut_engine.projects import ProjectStore

from .analysis_fakes import FakeTranscriber, fake_engines, speechy, tone
from .conftest import TOKEN
from .test_analysis_pipeline import cfg_dir, make_ready_project, wait_task  # noqa: F401


class FakeFaces:
    def detect(self, rgb):
        return [Face(x=0.1, y=0.4, w=0.1, h=0.15, score=0.91)]


def ff(args):
    subprocess.run([find_tool("ffmpeg"), "-nostdin", "-loglevel", "error", "-y", *args], check=True, creationflags=NO_WINDOW)


@pytest.fixture
def comp(projects_dir, cfg_dir, tmp_path, monkeypatch):  # noqa: F811
    if find_tool("ffmpeg") is None:
        pytest.skip("ffmpeg not installed")
    monkeypatch.setenv("STREAMCUT_ASSETS_DIR", str(tmp_path / "assets"))
    audio = np.concatenate([speechy(60), tone(3, amp=0.9), speechy(57)])
    chat = {"comments": [{"t": 59 + i * 0.1, "user": "u", "text": "KEKW", "emotes": ["KEKW"]} for i in range(80)]}
    pid = make_ready_project(projects_dir, audio, chat)
    video = tmp_path / "v.mp4"
    ff(["-f", "lavfi", "-i", "testsrc=size=640x360:rate=10", "-t", "120", "-c:v", "libx264", "-pix_fmt", "yuv420p", str(video)])
    store = ProjectStore(projects_dir)
    p = store.load(pid)
    p.paths.video = str(video)
    p.metadata.duration_s, p.metadata.width, p.metadata.height = 120, 640, 360
    store.save(p)
    app = create_app(token=TOKEN, projects_dir=projects_dir, analysis_engines=lambda: fake_engines(FakeTranscriber()),
                     face_detector=FakeFaces)
    with TestClient(app, headers={"X-Engine-Token": TOKEN}) as c, c.websocket_connect(f"/ws?token={TOKEN}") as ws:
        ws.receive_text()
        assert wait_task(ws, c.post(f"/projects/{pid}/analysis", json={}).json()["id"])[-1]["status"] == "done"
        mid = c.get(f"/projects/{pid}/moments").json()["moments"][0]["id"]
        yield c, pid, mid, tmp_path


def test_clip_view_defaults_and_face_crop(comp):
    c, pid, mid, _ = comp
    view = c.get(f"/projects/{pid}/clips/{mid}/composition").json()
    assert view["frame"] == {"preset": "9:16", "width": 1080, "height": 1920}
    assert view["layout"] == "clean"
    assert view["crop"]["source"] == "face" and view["crop"]["confidence"] == pytest.approx(0.91)
    assert view["clip"]["subtitles"]["w"] == 64 and view["clip"]["banner"]["x"] == 30
    assert view["warnings"] == []  # default positions are safe for TikTok
    assert {z["side"]: z["px"] for z in view["zones"]} == {"top": 240, "bottom": 660, "right": 300}
    assert view["source_width"] == 640


def test_positions_survive_format_change(comp):
    c, pid, mid, _ = comp
    clip = c.get(f"/projects/{pid}/clips/{mid}/composition").json()["clip"]
    clip["subtitles"].update(x=12.5, y=55)
    clip["layout"] = "pip"
    clip["pip"]["corner"] = "tl"
    saved = c.put(f"/projects/{pid}/clips/{mid}/composition", json=clip).json()
    assert saved["layout"] == "pip" and saved["clip"]["subtitles"]["x"] == 12.5
    batch = c.get(f"/projects/{pid}/composition").json()
    batch["format"] = {"preset": "1:1", "width": 720, "height": 500}  # the preset wins over stray sizes
    assert c.put(f"/projects/{pid}/composition", json=batch).json()["format"] == {"preset": "1:1", "width": 1080, "height": 1080}
    view = c.get(f"/projects/{pid}/clips/{mid}/composition").json()
    assert view["clip"]["subtitles"]["x"] == 12.5 and view["clip"]["subtitles"]["y"] == 55
    assert view["zones_approximate"] is True


def test_banner_warning_in_button_zone(comp):
    c, pid, mid, tmp = comp
    png = tmp / "logo.png"
    ff(["-f", "lavfi", "-i", "color=c=white@0.6:s=400x100,format=rgba", "-frames:v", "1", str(png)])
    info = c.post(f"/projects/{pid}/banner", json={"path": str(png)}).json()
    assert info["has_alpha"] and info["width"] == 400
    assert c.get(f"/projects/{pid}/assets/{info['asset']}").status_code == 200
    clip = c.get(f"/projects/{pid}/clips/{mid}/composition").json()["clip"]
    clip["banner"].update(y=88)
    view = c.put(f"/projects/{pid}/clips/{mid}/composition", json=clip).json()
    assert {"overlay": "banner", "side": "bottom", "platform": "tiktok"} in view["warnings"]
    clip["banner"].update(y=40)
    assert c.put(f"/projects/{pid}/clips/{mid}/composition", json=clip).json()["warnings"] == []
    jpg = tmp / "logo.jpg"
    ff(["-f", "lavfi", "-i", "color=c=white:s=40x10", "-frames:v", "1", str(jpg)])
    assert c.post(f"/projects/{pid}/banner", json={"path": str(jpg)}).json()["code"] == "unsupported_format"


@pytest.mark.parametrize("layout", ["clean", "split", "pip"])
def test_preview_frame_for_each_layout(comp, layout):
    c, pid, mid, _ = comp
    batch = c.get(f"/projects/{pid}/composition").json()
    batch["layout"] = layout
    c.put(f"/projects/{pid}/composition", json=batch)
    r = c.get(f"/projects/{pid}/clips/{mid}/preview?t=2")
    assert r.status_code == 200 and r.content[:2] == b"\xff\xd8"


def test_backgrounds_library(comp):
    c, pid, mid, tmp = comp
    bgs = c.get("/backgrounds").json()
    assert {"blur", "grad-purple", "night"} <= {b["id"] for b in bgs}
    assert c.get("/backgrounds/grad-purple/thumb").status_code == 200  # generated by ffmpeg on demand
    img = tmp / "city.png"
    ff(["-f", "lavfi", "-i", "color=c=blue:s=320x240", "-frames:v", "1", str(img)])
    added = c.post("/backgrounds", json={"path": str(img), "name": "Мой город", "category": "city"}).json()
    assert added["category"] == "city" and not added["builtin"]
    batch = c.get(f"/projects/{pid}/composition").json()
    batch["background_id"] = added["id"]
    c.put(f"/projects/{pid}/composition", json=batch)
    clip = c.get(f"/projects/{pid}/clips/{mid}/composition").json()["clip"]
    clip["fill"] = "fit"
    c.put(f"/projects/{pid}/clips/{mid}/composition", json=clip)
    assert c.get(f"/projects/{pid}/clips/{mid}/preview?t=1").status_code == 200
