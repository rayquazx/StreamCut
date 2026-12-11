import json
import os
import threading
import time
from pathlib import Path

import psutil
import pytest

from streamcut_engine.media import encoders
from streamcut_engine.media.ffmpeg import _run_ffmpeg
from streamcut_engine.media.tools import find_tool
from streamcut_engine.resources import governor

from .conftest import TOKEN


def test_settings_persist_and_apply(client):
    view = client.get("/settings").json()
    assert view["settings"]["cpu_limit"] == 100 and view["threads"] == view["cpu_count"]
    assert view["export_dir"].endswith("exports")  # isolated by conftest
    s = view["settings"] | {"cpu_limit": 25, "priority": "low", "language": "en", "parallel_exports": 2}
    out = client.put("/settings", json=s).json()
    assert out["threads"] == max(1, round(view["cpu_count"] * 0.25))
    assert governor.threads() == out["threads"] and governor.priority == "low"
    saved = json.loads(Path(os.environ["STREAMCUT_SETTINGS_FILE"]).read_text(encoding="utf-8"))
    assert saved["language"] == "en" and saved["parallel_exports"] == 2
    assert client.put("/settings", json=s | {"cpu_limit": 5}).status_code == 422


def test_broken_settings_file_falls_back_to_defaults(tmp_path):
    from streamcut_engine.settings import SettingsStore

    f = tmp_path / "s.json"
    f.write_text("{not json", encoding="utf-8")
    assert SettingsStore(f).current.cpu_limit == 100


def test_setup_completed_new_install_vs_existing_settings(tmp_path):
    from streamcut_engine.settings import SettingsStore

    fresh = SettingsStore(tmp_path / "none" / "settings.json")
    assert fresh.current.setup_completed is False  # new install: the first-run wizard shows

    old = tmp_path / "old.json"
    old.write_text(json.dumps({"language": "en", "whisper_model": "medium"}), encoding="utf-8")
    assert SettingsStore(old).current.setup_completed is True  # used before the wizard existed

    done = SettingsStore(fresh.path)
    done.put(done.current.model_copy(update={"setup_completed": True}))
    assert SettingsStore(fresh.path).current.setup_completed is True
    again = SettingsStore(fresh.path)
    again.put(again.current.model_copy(update={"setup_completed": False}))  # «Пройти заново»
    assert SettingsStore(fresh.path).current.setup_completed is False


def test_system_snapshot(client):
    snap = client.get("/system").json()
    assert 0 <= snap["cpu_percent"] <= 100
    assert snap["ram_total_bytes"] > snap["ram_used_bytes"] > 0
    assert snap["disks"] and snap["disks"][0]["free_bytes"] > 0
    assert any(p["label"] == "engine" and p["pid"] == os.getpid() for p in snap["processes"])
    assert snap["paused"] is False


def test_pause_suspends_running_ffmpeg_and_resume_finishes(tmp_path):
    if find_tool("ffmpeg") is None:
        pytest.skip("ffmpeg not installed")
    out = tmp_path / "o.mp4"
    done = threading.Event()
    err: list[BaseException] = []

    def run():
        try:  # ~2.5 s of real-time encoding
            _run_ffmpeg(["-re", "-f", "lavfi", "-i", "testsrc=size=320x240:rate=30:d=2.5", "-c:v", "libx264", str(out)],
                        2.5, threading.Event())
        except BaseException as exc:  # noqa: BLE001
            err.append(exc)
        finally:
            done.set()

    threading.Thread(target=run, daemon=True).start()
    deadline = time.time() + 5
    while not governor.labels() and time.time() < deadline:
        time.sleep(0.05)
    pid = next(iter(governor.labels()))
    time.sleep(0.4)
    governor.pause()
    assert psutil.Process(pid).status() == psutil.STATUS_STOPPED
    time.sleep(3.0)  # longer than the whole job: it must not finish while paused
    assert not done.is_set()
    governor.resume()
    assert done.wait(10) and not err
    assert out.stat().st_size > 0


def test_wait_if_paused_returns_on_cancel():
    governor.pause()
    cancel = threading.Event()
    t = threading.Thread(target=governor.wait_if_paused, args=(cancel,))
    t.start()
    time.sleep(0.3)
    assert t.is_alive()
    cancel.set()
    t.join(2)
    assert not t.is_alive()


def test_soft_ram_limit_holds_heavy_jobs():
    governor.configure(100, 1.0, "normal")
    assert governor.memory_ok(0) is (governor.app_rss() < 2**30)
    assert governor.memory_ok(2 * 2**30) is False  # 2 GB more than a 1 GB limit
    cancel = threading.Event()
    t = threading.Thread(target=governor.wait_for_memory, args=(2 * 2**30, cancel, 0.05))
    t.start()
    time.sleep(0.3)
    assert t.is_alive() and governor.waiting_for_memory == 1
    cancel.set()
    t.join(2)
    assert governor.waiting_for_memory == 0


def test_encoder_selection_falls_back_to_cpu(monkeypatch):
    assert encoders.select("h264", "cpu").id == "libx264"
    assert encoders.select("vp9", "auto").id == "libvpx-vp9"
    monkeypatch.setattr(encoders, "_probe", lambda _id: False)
    assert encoders.select("h264", "auto").kind == "cpu"
    monkeypatch.setattr(encoders, "_probe", lambda eid: eid == "h264_amf")
    assert encoders.select("h264", "auto").id == "h264_amf"
    assert encoders.select("h264", "nvenc").kind == "cpu"  # asked for NVENC, not available


@pytest.mark.parametrize("codec", ["h264", "hevc"])
def test_auto_prefers_nvenc_for_h264_and_hevc(monkeypatch, codec):
    monkeypatch.setattr(encoders, "_probe", lambda eid: eid.endswith(("_nvenc", "_amf", "_qsv")))
    enc = encoders.select(codec, "auto")
    assert (enc.id, enc.label, enc.hardware) == (f"{codec}_nvenc", "NVENC", True)  # NVENC first of several
    assert encoders.select(codec, "nvenc").id == f"{codec}_nvenc"
    assert encoders.select(codec, "cpu").id == {"h264": "libx264", "hevc": "libx265"}[codec]


def test_pause_endpoints_flag_tasks_and_ws_pushes_system(client):
    with client.websocket_connect(f"/ws?token={TOKEN}") as ws:
        assert json.loads(ws.receive_text())["type"] == "hello"
        assert json.loads(ws.receive_text())["type"] == "system"  # first snapshot right away
        task = client.post("/tasks/demo", json={"duration_s": 5, "steps": 50}).json()
        assert client.post("/system/pause").json() == {"paused": True}
        seen_paused = False
        for _ in range(60):
            msg = json.loads(ws.receive_text())
            if msg["type"] == "task" and msg["task"]["id"] == task["id"] and msg["task"]["paused"]:
                seen_paused = True
                break
        assert seen_paused
        assert client.get("/system").json()["paused"] is True
        assert client.post("/system/resume").json() == {"paused": False}
        client.post(f"/tasks/{task['id']}/cancel")
