"""App settings in <data dir>/settings.json (override: STREAMCUT_SETTINGS_FILE). Applied on the fly."""

from __future__ import annotations

import json
import logging
import os
import threading
from collections.abc import Callable
from pathlib import Path

import psutil

from .analysis.cache import write_json_atomic
from . import cache
from .config import default_projects_dir, videos_dir
from .models import data_dir
from .resources import governor
from .schemas import AppSettings, SettingsView

log = logging.getLogger(__name__)


def settings_file() -> Path:
    env = os.environ.get("STREAMCUT_SETTINGS_FILE")
    return Path(env) if env else data_dir() / "settings.json"


def default_export_dir() -> Path:
    env = os.environ.get("STREAMCUT_EXPORT_DIR")
    return Path(env) if env else videos_dir() / "StreamCut" / "клипы"


class SettingsStore:
    def __init__(self, path: Path | None = None) -> None:
        self.path = path or settings_file()
        self._lock = threading.Lock()
        self._listeners: list[Callable[[AppSettings], None]] = []
        self.current = self._read()
        self._apply(self.current)

    def _read(self) -> AppSettings:
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                # settings.json from before the first-run wizard: that user has already set the app up
                data.setdefault("setup_completed", True)
            return AppSettings.model_validate(data)
        except FileNotFoundError:
            return AppSettings()
        except (ValueError, OSError) as exc:  # broken file: keep defaults, do not crash the engine
            log.warning("settings file unreadable (%s), using defaults", exc)
            return AppSettings()

    def on_change(self, fn: Callable[[AppSettings], None]) -> None:
        self._listeners.append(fn)

    @staticmethod
    def _apply(s: AppSettings) -> None:
        governor.configure(s.cpu_limit, s.ram_limit_gb, s.priority)
        cache.configure(Path(s.cache_dir) if s.cache_dir else None)

    def put(self, s: AppSettings) -> AppSettings:
        with self._lock:
            write_json_atomic(self.path, s.model_dump(mode="json"))
            self.current = s
        self._apply(s)
        for fn in self._listeners:
            fn(s)
        return s

    def projects_dir(self) -> Path:
        return Path(self.current.projects_dir) if self.current.projects_dir else default_projects_dir()

    def export_dir(self) -> Path:
        return Path(self.current.export_dir) if self.current.export_dir else default_export_dir()

    def view(self) -> SettingsView:
        vm = psutil.virtual_memory()
        return SettingsView(
            settings=self.current, projects_dir=str(self.projects_dir()), export_dir=str(self.export_dir()),
            cache_dir=self.current.cache_dir,
            cpu_count=psutil.cpu_count(logical=True) or 1, ram_total_gb=round(vm.total / 2**30, 1),
            threads=governor.threads(),
        )
