"""ffmpeg runs: stall watchdog with retries, whole process tree killed, no EcoQoS on our processes."""

from __future__ import annotations

import subprocess
import sys
import threading
import time
from pathlib import Path

import psutil
import pytest

from streamcut_engine.errors import EngineError
from streamcut_engine.media import ffmpeg
from streamcut_engine.resources import governor, kill_tree, power

FAKE = r'''
import sys, time, pathlib
log = pathlib.Path(sys.argv[1])
with log.open("a") as f:
    f.write("run\n")
runs = len(log.read_text().splitlines())
mode = sys.argv[2]
print("out_time_us=1000000", flush=True)
print("progress=continue", flush=True)
if mode == "stall" or (mode == "stall-once" and runs == 1):
    time.sleep(120)
for i in range(2, 5):
    print(f"out_time_us={i}000000", flush=True)
    time.sleep(0.05)
print("progress=end", flush=True)
'''


@pytest.fixture
def fake_ffmpeg(tmp_path, monkeypatch):
    """A .cmd wrapper -> python: a real child process tree, like a shell-launched tool."""
    script = tmp_path / "fake_ffmpeg.py"
    script.write_text(FAKE, encoding="utf-8")
    runs = tmp_path / "runs.txt"

    def use(mode: str) -> Path:
        if sys.platform == "win32":
            wrapper = tmp_path / "ffmpeg.cmd"
            wrapper.write_text(f'@"{sys.executable}" "{script}" "{runs}" {mode}\r\n', encoding="utf-8")
        else:
            wrapper = tmp_path / "ffmpeg"
            wrapper.write_text(f'#!/bin/sh\nexec "{sys.executable}" "{script}" "{runs}" {mode}\n', encoding="utf-8")
            wrapper.chmod(0o755)
        monkeypatch.setattr(ffmpeg, "require_tool", lambda _name: str(wrapper))
        return runs

    return use


def _no_python_children() -> bool:
    deadline = time.time() + 5
    while time.time() < deadline:
        kids = [c for c in psutil.Process().children(recursive=True) if "python" in c.name().lower()]
        if not kids:
            return True
        time.sleep(0.1)
    return False


def test_finished_by_exit_code_not_percentage(fake_ffmpeg):
    runs = fake_ffmpeg("ok")
    seen = []
    ffmpeg._run_ffmpeg(["out.wav"], 100.0, threading.Event(), seen.append)  # 4 s of 100: never "100 %"
    assert seen[-1] == pytest.approx(0.04)
    assert len(runs.read_text().splitlines()) == 1


def test_a_stall_is_retried(fake_ffmpeg):
    runs = fake_ffmpeg("stall-once")
    ffmpeg._run_ffmpeg(["out.wav"], 4.0, threading.Event(), stall_s=1.0)
    assert len(runs.read_text().splitlines()) == 2
    assert _no_python_children()


def test_a_persistent_stall_fails_after_retries_and_kills_the_tree(fake_ffmpeg):
    runs = fake_ffmpeg("stall")
    started = time.monotonic()
    with pytest.raises(EngineError) as err:
        ffmpeg._run_ffmpeg(["out.wav"], 4.0, threading.Event(), stall_s=1.0)
    assert err.value.code == "ffmpeg_stalled"
    assert len(runs.read_text().splitlines()) == ffmpeg.STALL_RETRIES + 1
    assert time.monotonic() - started < 30
    assert _no_python_children()  # the grandchild python is gone too, not only the .cmd shell


def test_cancel_kills_the_whole_tree(fake_ffmpeg):
    fake_ffmpeg("stall")
    cancel = threading.Event()
    threading.Timer(0.5, cancel.set).start()
    with pytest.raises(ffmpeg.Cancelled):
        ffmpeg._run_ffmpeg(["out.wav"], 4.0, cancel, stall_s=30.0)
    assert _no_python_children()


def test_kill_tree_kills_grandchildren():
    code = "import subprocess, sys, time; subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)']); time.sleep(60)"
    proc = subprocess.Popen([sys.executable, "-c", code])
    deadline = time.time() + 10
    while not psutil.Process(proc.pid).children() and time.time() < deadline:
        time.sleep(0.05)
    time.sleep(0.5)  # a venv python.exe is a launcher: the tree is launcher -> python -> launcher -> python
    tree = psutil.Process(proc.pid).children(recursive=True)
    assert len(tree) >= 1
    assert kill_tree(proc.pid) == len(tree) + 1
    assert not any(p.is_running() and p.status() != psutil.STATUS_ZOMBIE for p in tree)
    proc.wait(5)


@pytest.mark.skipif(sys.platform != "win32", reason="EcoQoS is Windows-only")
def test_registered_processes_opt_out_of_efficiency_mode():
    proc = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"])
    try:
        assert not power.full_speed_opt_out(proc.pid)
        governor.register(proc)
        assert power.full_speed_opt_out(proc.pid)
        assert power.is_throttled(proc.pid) is False
    finally:
        governor.unregister(proc)
        proc.kill()
        proc.wait()


@pytest.mark.skipif(sys.platform != "win32", reason="EcoQoS is Windows-only")
def test_engine_itself_opts_out():
    governor.configure(governor.cpu_limit, governor.ram_limit_gb, governor.priority)
    assert power.full_speed_opt_out(psutil.Process().pid)


def test_url_queries_are_cut_from_the_logged_command():
    line = ffmpeg._cmd_for_log(["ffmpeg", "-i", "https://cdn.example/v.m3u8?sig=SECRET&token=abc", "out file.mp4"])
    assert "SECRET" not in line and "https://cdn.example/v.m3u8?…" in line and '"out file.mp4"' in line
