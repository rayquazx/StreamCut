"""System snapshot for the header widget: CPU / RAM / GPU / disk and who uses them."""

from __future__ import annotations

import logging
import os
import shutil
import subprocess
import threading
import time
from pathlib import Path

import psutil

from ..media.tools import NO_WINDOW
from ..schemas import DiskInfo, GpuInfo, ProcessUsage, SystemSnapshot
from . import governor

log = logging.getLogger(__name__)

GPU_CACHE_S = 3.0
_gpu_lock = threading.Lock()
_gpu_cache: tuple[float, GpuInfo | None] = (0.0, None)
_proc_cache: dict[int, psutil.Process] = {}  # cpu_percent needs the same Process object between calls


def _nvidia_smi() -> GpuInfo | None:
    exe = shutil.which("nvidia-smi")
    if exe is None:
        return None
    try:
        out = subprocess.run(
            [exe, "--query-gpu=name,utilization.gpu,memory.used,memory.total", "--format=csv,noheader,nounits"],
            capture_output=True, text=True, timeout=3, creationflags=NO_WINDOW,
        ).stdout.strip().splitlines()
    except (OSError, subprocess.SubprocessError):
        return None
    if not out:
        return None
    parts = [p.strip() for p in out[0].split(",")]
    try:
        return GpuInfo(name=parts[0], util_percent=float(parts[1]), mem_used_bytes=int(float(parts[2]) * 2**20),
                       mem_total_bytes=int(float(parts[3]) * 2**20))
    except (IndexError, ValueError):
        return GpuInfo(name=parts[0])


def gpu() -> GpuInfo | None:
    global _gpu_cache
    with _gpu_lock:
        at, info = _gpu_cache
        if time.monotonic() - at < GPU_CACHE_S:
            return info
        info = _nvidia_smi()
        _gpu_cache = (time.monotonic(), info)
        return info


def _disk(path: Path) -> DiskInfo | None:
    probe = path
    while not probe.exists() and probe.parent != probe:
        probe = probe.parent
    try:
        usage = shutil.disk_usage(probe)
    except OSError:
        return None
    return DiskInfo(path=str(path), free_bytes=usage.free, total_bytes=usage.total)


def _tracked(pid: int) -> psutil.Process | None:
    proc = _proc_cache.get(pid)
    if proc is None:
        try:
            proc = psutil.Process(pid)
            proc.cpu_percent(None)  # prime
        except psutil.Error:
            return None
        _proc_cache[pid] = proc
    return proc


def _app_processes() -> list[tuple[psutil.Process, str]]:
    """Engine + its children (ffmpeg) + the Electron app tree (pid from the app via env)."""
    out: list[tuple[psutil.Process, str]] = []
    labels = governor.labels()
    try:
        me = psutil.Process()
        out.append((me, "engine"))
        for child in me.children(recursive=True):
            out.append((child, labels.get(child.pid, "engine")))
    except psutil.Error:
        pass
    app_pid = os.environ.get("STREAMCUT_APP_PID")
    if app_pid and app_pid.isdigit():
        try:
            app = psutil.Process(int(app_pid))
            out.append((app, "app"))
            seen = {p.pid for p, _ in out}
            for child in app.children(recursive=True):
                if child.pid not in seen:
                    out.append((child, "app"))
        except psutil.Error:
            pass
    return out


def snapshot(dirs: list[Path]) -> SystemSnapshot:
    cores = psutil.cpu_count(logical=True) or 1
    vm = psutil.virtual_memory()
    procs: list[ProcessUsage] = []
    alive: set[int] = set()
    for proc, label in _app_processes():
        tracked = _tracked(proc.pid)
        if tracked is None:
            continue
        alive.add(proc.pid)
        try:
            cpu = tracked.cpu_percent(None) / cores
            rss = tracked.memory_info().rss
            name = tracked.name()
        except psutil.Error:
            continue
        procs.append(ProcessUsage(pid=proc.pid, name=name, label=label, cpu_percent=round(cpu, 1), rss_bytes=rss))
    for pid in list(_proc_cache):
        if pid not in alive:
            _proc_cache.pop(pid, None)
    procs.sort(key=lambda p: (p.cpu_percent, p.rss_bytes), reverse=True)
    disks: list[DiskInfo] = []
    seen_roots: set[str] = set()
    for d in dirs:
        info = _disk(d)
        root = Path(d).anchor
        if info is not None and root not in seen_roots:
            seen_roots.add(root)
            disks.append(info)
    return SystemSnapshot(
        cpu_percent=psutil.cpu_percent(None), ram_used_bytes=vm.total - vm.available, ram_total_bytes=vm.total,
        disks=disks, gpu=gpu(), processes=procs[:12],
        app_cpu_percent=round(sum(p.cpu_percent for p in procs), 1), app_rss_bytes=sum(p.rss_bytes for p in procs),
        paused=governor.paused, waiting_for_memory=governor.waiting_for_memory > 0,
    )
