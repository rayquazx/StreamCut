"""Resource governor: processing threads from the CPU limit, process priority, global pause,
soft RAM limit. Every ffmpeg the engine starts is registered here so limits and pause apply
to running work immediately (psutil suspend/resume, priority changes)."""

from __future__ import annotations

import contextvars
import logging
import os
import subprocess
import sys
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass

import psutil

from . import power

log = logging.getLogger(__name__)

# What the current task does ("export", "analysis", ...): set by the task manager, copied into threads.
task_label: contextvars.ContextVar[str] = contextvars.ContextVar("task_label", default="engine")
# Which task started the process (TaskInfo.id): the UI shows "ffmpeg · PID · CPU" next to its progress.
task_id: contextvars.ContextVar[str | None] = contextvars.ContextVar("task_id", default=None)


@dataclass
class _Proc:
    pid: int
    popen: subprocess.Popen[str] | None  # None: a process started by a library (yt-dlp's ffmpeg)
    label: str
    ps: psutil.Process | None
    task_id: str | None = None

    def alive(self) -> bool:
        if self.popen is not None:
            return self.popen.poll() is None
        try:
            return self.ps is not None and self.ps.is_running() and self.ps.status() != psutil.STATUS_ZOMBIE
        except psutil.Error:
            return False


def kill_tree(pid: int) -> int:
    """Kill a process and all its descendants (children first). Returns how many were killed."""
    try:
        root = psutil.Process(pid)
        procs = [*root.children(recursive=True), root]
    except psutil.Error:
        return 0
    killed = 0
    for proc in procs:
        try:
            proc.kill()
            killed += 1
        except psutil.Error:
            pass  # already gone
    psutil.wait_procs(procs, timeout=3)
    return killed


def full_speed(pid: int, priority: str = "normal") -> None:
    """Normal priority (unless the user chose low) and no EcoQoS for a process we depend on."""
    try:
        ps = psutil.Process(pid)
        if sys.platform == "win32":
            low = {psutil.IDLE_PRIORITY_CLASS, psutil.BELOW_NORMAL_PRIORITY_CLASS}
            if priority != "low" and ps.nice() in low:  # inherited from a throttled parent
                ps.nice(psutil.NORMAL_PRIORITY_CLASS)
    except (psutil.Error, OSError) as exc:
        log.debug("priority of %s: %s", pid, exc)
    power.disable_throttling(pid)


class Governor:
    def __init__(self) -> None:
        self.cpu_limit = 100
        self.ram_limit_gb: float | None = None
        self.priority = "normal"
        self._running = threading.Event()
        self._running.set()
        self._lock = threading.Lock()
        self._procs: dict[int, _Proc] = {}
        self._listeners: list[Callable[[bool], None]] = []
        self.waiting_for_memory = 0

    # --- limits ------------------------------------------------------------------
    def configure(self, cpu_limit: int, ram_limit_gb: float | None, priority: str) -> None:
        changed_priority = priority != self.priority
        self.cpu_limit, self.ram_limit_gb, self.priority = cpu_limit, ram_limit_gb, priority
        if changed_priority:
            for p in self._live():
                self._apply_priority(p)
        full_speed(os.getpid(), priority)  # the engine itself (whisper, YAMNet): never in Efficiency mode
        log.info("limits: cpu %s%% (%s threads), ram %s GB, priority %s", cpu_limit, self.threads(), ram_limit_gb, priority)

    def threads(self) -> int:
        """Processing threads allowed by the CPU limit (ffmpeg -threads, ONNX, whisper)."""
        cores = psutil.cpu_count(logical=True) or os.cpu_count() or 4
        return max(1, round(cores * self.cpu_limit / 100))

    def limited(self) -> bool:
        return self.cpu_limit < 100

    def _apply_priority(self, p: _Proc) -> None:
        if p.ps is None:
            return
        try:
            if sys.platform == "win32":
                p.ps.nice(psutil.BELOW_NORMAL_PRIORITY_CLASS if self.priority == "low" else psutil.NORMAL_PRIORITY_CLASS)
            else:
                p.ps.nice(10 if self.priority == "low" else 0)
        except (psutil.Error, OSError) as exc:  # raising priority back may need rights on Unix
            log.debug("priority change failed for %s: %s", p.pid, exc)

    # --- processes -----------------------------------------------------------------
    def register(self, popen: subprocess.Popen[str], label: str | None = None) -> None:
        self._add(popen.pid, popen, label)

    def adopt(self, pid: int, label: str | None = None) -> bool:
        """Track a process started by a library (yt-dlp runs ffmpeg itself). False if already known."""
        with self._lock:
            if pid in self._procs:
                return False
        self._add(pid, None, label)
        return True

    def _add(self, pid: int, popen: subprocess.Popen[str] | None, label: str | None) -> None:
        try:
            ps: psutil.Process | None = psutil.Process(pid)
        except psutil.Error:
            ps = None
        p = _Proc(pid, popen, label or task_label.get(), ps, task_id.get())
        with self._lock:
            self._procs[pid] = p
        self._apply_priority(p)
        power.disable_throttling(pid)  # no EcoQoS even when the window is minimized
        if not self._running.is_set():
            self._suspend(p)

    def unregister(self, popen: subprocess.Popen[str] | int) -> None:
        with self._lock:
            self._procs.pop(popen if isinstance(popen, int) else popen.pid, None)

    def _live(self) -> list[_Proc]:
        with self._lock:
            procs = list(self._procs.values())
        live = [p for p in procs if p.alive()]
        with self._lock:
            for p in procs:
                if p.popen is None and p not in live:
                    self._procs.pop(p.pid, None)  # adopted processes are never unregistered by hand
        return live

    def labels(self) -> dict[int, str]:
        return {p.pid: p.label for p in self._live()}

    def task_ids(self) -> dict[int, str]:
        return {p.pid: p.task_id for p in self._live() if p.task_id}

    @staticmethod
    def _suspend(p: _Proc) -> None:
        try:
            if p.ps is not None:
                p.ps.suspend()
        except psutil.Error as exc:
            log.debug("suspend %s failed: %s", p.pid, exc)

    @staticmethod
    def _resume(p: _Proc) -> None:
        try:
            if p.ps is not None:
                p.ps.resume()
        except psutil.Error as exc:
            log.debug("resume %s failed: %s", p.pid, exc)

    # --- pause ---------------------------------------------------------------------
    @property
    def paused(self) -> bool:
        return not self._running.is_set()

    def on_pause_change(self, fn: Callable[[bool], None]) -> None:
        self._listeners.append(fn)

    def pause(self) -> None:
        if self.paused:
            return
        self._running.clear()
        for p in self._live():
            self._suspend(p)
        log.info("processing paused")
        for fn in self._listeners:
            fn(True)

    def resume(self) -> None:
        if not self.paused:
            return
        self._running.set()
        for p in self._live():
            self._resume(p)
        log.info("processing resumed")
        for fn in self._listeners:
            fn(False)

    def wait_if_paused(self, cancel: threading.Event | None = None) -> None:
        """Block a worker thread at a safe point while paused (returns early on cancel)."""
        while not self._running.wait(0.2):
            if cancel is not None and cancel.is_set():
                return

    # --- memory --------------------------------------------------------------------
    def app_rss(self) -> int:
        total = 0
        try:
            me = psutil.Process()
            for proc in [me, *me.children(recursive=True)]:
                try:
                    total += proc.memory_info().rss
                except psutil.Error:
                    pass
        except psutil.Error:
            pass
        return total

    def memory_ok(self, need_bytes: int = 0) -> bool:
        avail = psutil.virtual_memory().available
        if avail < need_bytes + 512 * 2**20:  # keep the OS breathing
            return False
        if self.ram_limit_gb is not None and self.app_rss() + need_bytes > self.ram_limit_gb * 2**30:
            return False
        return True

    def wait_for_memory(self, need_bytes: int, cancel: threading.Event | None = None, poll_s: float = 1.0) -> None:
        """Hold a heavy job until memory allows it (the soft RAM limit)."""
        if self.memory_ok(need_bytes):
            return
        self.waiting_for_memory += 1
        log.info("waiting for memory: need %d MB", need_bytes // 2**20)
        try:
            while not self.memory_ok(need_bytes):
                if cancel is not None and cancel.wait(poll_s):
                    return
                if cancel is None:
                    time.sleep(poll_s)
        finally:
            self.waiting_for_memory -= 1


governor = Governor()
