"""System monitor for the header widget: CPU / RAM / GPU / disk / temperatures, who uses them,
peaks over 5 minutes. Sampled every 1.5 s in its own thread; requests and the WebSocket only read
the latest snapshot, so the widget costs the same whatever the number of windows."""

from __future__ import annotations

import logging
import os
import shutil
import subprocess
import threading
import time
from collections import deque
from collections.abc import Callable
from pathlib import Path

import psutil

from ..media.tools import NO_WINDOW
from ..schemas import DiskInfo, GpuInfo, ProcessUsage, SystemSnapshot
from . import governor

log = logging.getLogger(__name__)

INTERVAL_S = 1.5
GPU_EVERY_S = 3.0
PEAK_WINDOW_S = 300.0


class PeakRss:
    """Peak resident memory of this process while a job runs (sampled in a daemon thread)."""

    def __init__(self, interval_s: float = 0.5) -> None:
        self._proc = psutil.Process()
        self._interval = interval_s
        self._stop = threading.Event()
        self.peak = self._rss()
        self._thread = threading.Thread(target=self._loop, name="peak-rss", daemon=True)
        self._thread.start()

    def _rss(self) -> int:
        try:
            return self._proc.memory_info().rss
        except psutil.Error:
            return 0

    def _loop(self) -> None:
        while not self._stop.wait(self._interval):
            self.peak = max(self.peak, self._rss())

    def stop(self) -> float:
        """Stops sampling, returns the peak in MB."""
        self._stop.set()
        self.peak = max(self.peak, self._rss())
        return round(self.peak / 2**20, 1)


def _nvidia_smi() -> GpuInfo | None:
    exe = shutil.which("nvidia-smi")
    if exe is None:
        return None
    try:
        out = subprocess.run(
            [exe, "--query-gpu=name,utilization.gpu,memory.used,memory.total,temperature.gpu",
             "--format=csv,noheader,nounits"],
            capture_output=True, text=True, timeout=3, creationflags=NO_WINDOW,
        ).stdout.strip().splitlines()
    except (OSError, subprocess.SubprocessError):
        return None
    if not out:
        return None
    parts = [p.strip() for p in out[0].split(",")]

    def num(i: int) -> float | None:
        try:
            return float(parts[i])
        except (IndexError, ValueError):
            return None

    used, total = num(2), num(3)
    return GpuInfo(name=parts[0], util_percent=num(1), temp_c=num(4),
                   mem_used_bytes=int(used * 2**20) if used is not None else None,
                   mem_total_bytes=int(total * 2**20) if total is not None else None)


def _cpu_temp() -> float | None:
    """Only where the OS exposes it without drivers (Linux). Windows / macOS: None."""
    fn = getattr(psutil, "sensors_temperatures", None)
    if fn is None:
        return None
    try:
        temps = fn() or {}
    except (OSError, RuntimeError):
        return None
    for key in ("coretemp", "k10temp", "cpu_thermal", "acpitz"):
        if temps.get(key):
            return round(max(t.current for t in temps[key]), 1)
    return None


def _disk(path: Path) -> DiskInfo | None:
    probe = path
    while not probe.exists() and probe.parent != probe:
        probe = probe.parent
    try:
        usage = shutil.disk_usage(probe)
    except OSError:
        return None
    return DiskInfo(path=str(path), free_bytes=usage.free, total_bytes=usage.total)


class Monitor:
    def __init__(self, dirs: Callable[[], list[Path]], active_kinds: Callable[[], list[str]] = list) -> None:
        self.dirs = dirs
        self.active_kinds = active_kinds
        self._latest: SystemSnapshot | None = None
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._procs: dict[int, psutil.Process] = {}
        self._task_ids: dict[int, str] = {}
        self._history: deque[tuple[float, float, float, float | None]] = deque()
        self._gpu: tuple[float, GpuInfo | None] = (0.0, None)
        self._cost = 0.0

    # --- lifecycle ---------------------------------------------------------------
    def start(self) -> None:
        if self._thread is None:
            self._thread = threading.Thread(target=self._loop, name="system-monitor", daemon=True)
            self._thread.start()

    def stop(self) -> None:
        self._stop.set()

    def latest(self) -> SystemSnapshot:
        with self._lock:
            snap = self._latest
        return snap if snap is not None else self.sample()

    def _loop(self) -> None:
        psutil.cpu_percent(None)
        while not self._stop.wait(INTERVAL_S):
            t0 = time.thread_time()
            try:
                snap = self.sample()
            except Exception:  # noqa: BLE001 - the monitor must never die
                log.exception("system sample failed")
                continue
            spent = time.thread_time() - t0
            cores = psutil.cpu_count(logical=True) or 1
            self._cost = round(spent / INTERVAL_S / cores * 100, 3)
            with self._lock:
                self._latest = snap

    # --- sampling ----------------------------------------------------------------
    def _gpu_info(self) -> GpuInfo | None:
        at, info = self._gpu
        if time.monotonic() - at >= GPU_EVERY_S:
            info = _nvidia_smi()
            self._gpu = (time.monotonic(), info)
        return info

    def _tracked(self, pid: int) -> psutil.Process | None:
        proc = self._procs.get(pid)
        if proc is None:
            try:
                proc = psutil.Process(pid)
                proc.cpu_percent(None)  # prime: cpu_percent needs the same object between calls
            except psutil.Error:
                return None
            self._procs[pid] = proc
        return proc

    def _app_processes(self) -> list[tuple[psutil.Process, str]]:
        """Engine (labelled by its running tasks, e.g. analysis = whisper) + ffmpeg children + the app tree."""
        out: list[tuple[psutil.Process, str]] = []
        labels = governor.labels()
        self._task_ids = governor.task_ids()
        kinds = self.active_kinds()
        engine_label = next((k for k in kinds if k in ("analysis", "download", "model_download")), None) or "engine"
        try:
            me = psutil.Process()
            out.append((me, engine_label))
            for child in me.children(recursive=True):
                out.append((child, labels.get(child.pid, "engine")))
        except psutil.Error:
            pass
        app_pid = os.environ.get("STREAMCUT_APP_PID")
        if app_pid and app_pid.isdigit():
            try:
                app = psutil.Process(int(app_pid))
                seen = {p.pid for p, _ in out}
                out.append((app, "app"))
                for child in app.children(recursive=True):
                    if child.pid not in seen:
                        out.append((child, "app"))
            except psutil.Error:
                pass
        return out

    def sample(self) -> SystemSnapshot:
        cores = psutil.cpu_count(logical=True) or 1
        vm = psutil.virtual_memory()
        procs: list[ProcessUsage] = []
        alive: set[int] = set()
        for proc, label in self._app_processes():
            tracked = self._tracked(proc.pid)
            if tracked is None:
                continue
            alive.add(proc.pid)
            try:
                cpu = tracked.cpu_percent(None) / cores
                rss = tracked.memory_info().rss
                name = tracked.name()
            except psutil.Error:
                continue
            procs.append(ProcessUsage(pid=proc.pid, name=name, label=label, cpu_percent=round(cpu, 1), rss_bytes=rss,
                                      task_id=self._task_ids.get(proc.pid)))
        for pid in list(self._procs):
            if pid not in alive:
                self._procs.pop(pid, None)
        procs.sort(key=lambda p: (p.cpu_percent, p.rss_bytes), reverse=True)
        disks: list[DiskInfo] = []
        roots: set[str] = set()
        for d in self.dirs():
            info = _disk(d)
            if info is not None and Path(d).anchor not in roots:
                roots.add(Path(d).anchor)
                disks.append(info)
        gpu = self._gpu_info()
        cpu = psutil.cpu_percent(None)
        ram_pct = (vm.total - vm.available) / vm.total * 100
        now = time.monotonic()
        self._history.append((now, cpu, ram_pct, gpu.util_percent if gpu else None))
        while self._history and now - self._history[0][0] > PEAK_WINDOW_S:
            self._history.popleft()
        gpu_vals = [h[3] for h in self._history if h[3] is not None]
        return SystemSnapshot(
            cpu_percent=cpu, ram_used_bytes=vm.total - vm.available, ram_total_bytes=vm.total,
            disks=disks, gpu=gpu, processes=procs[:12],
            app_cpu_percent=round(sum(p.cpu_percent for p in procs), 1), app_rss_bytes=sum(p.rss_bytes for p in procs),
            paused=governor.paused, waiting_for_memory=governor.waiting_for_memory > 0,
            cpu_temp_c=_cpu_temp(),
            cpu_peak_5m=round(max(h[1] for h in self._history), 1),
            ram_peak_5m=round(max(h[2] for h in self._history), 1),
            gpu_peak_5m=round(max(gpu_vals), 1) if gpu_vals else None,
            sampler_cpu_percent=self._cost, taken_at=time.time(),
        )
