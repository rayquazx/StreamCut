"""Video adapters of this machine and whether each is integrated or discrete (laptops with two GPUs).

Detection is by adapter name (Windows: Win32_VideoController; macOS: system_profiler). It is a
heuristic, cached for the session; it only steers which hardware encoder "Integrated" /
"Discrete" pick.
"""

from __future__ import annotations

import json
import logging
import re
import subprocess
import sys
import threading

from ..schemas import GpuAdapter
from .tools import NO_WINDOW

log = logging.getLogger(__name__)

_lock = threading.Lock()
_cache: list[GpuAdapter] | None = None


def classify(name: str) -> tuple[str, str]:
    """(vendor, kind) from an adapter name."""
    n = name.lower()
    if "nvidia" in n or "geforce" in n or "quadro" in n or "rtx" in n:
        return "nvidia", "discrete"
    if "intel" in n:
        return "intel", "discrete" if re.search(r"arc.*[ab]\d{3}", n) else "integrated"  # Arc A770 vs Iris/UHD
    if "amd" in n or "radeon" in n or "ati " in n:
        discrete = bool(re.search(r"\b(rx|pro|vega \d|r9|r7|w\d{4})\b", n))
        return "amd", "discrete" if discrete else "integrated"
    if "apple" in n:
        return "apple", "integrated"
    return "other", "integrated"


def _windows_names() -> list[str]:
    out = subprocess.run(
        ["powershell", "-NoProfile", "-NonInteractive", "-Command",
         "Get-CimInstance Win32_VideoController | Select-Object -ExpandProperty Name | ConvertTo-Json"],
        capture_output=True, text=True, timeout=15, creationflags=NO_WINDOW,
    ).stdout.strip()
    if not out:
        return []
    data = json.loads(out)
    return [data] if isinstance(data, str) else [str(x) for x in data]


def _mac_names() -> list[str]:
    out = subprocess.run(["system_profiler", "SPDisplaysDataType", "-json"], capture_output=True, text=True, timeout=20).stdout
    items = json.loads(out or "{}").get("SPDisplaysDataType", [])
    return [str(i.get("sppci_model") or i.get("_name")) for i in items]


def list_gpus() -> list[GpuAdapter]:
    global _cache
    with _lock:
        if _cache is not None:
            return _cache
    names: list[str] = []
    try:
        if sys.platform == "win32":
            names = _windows_names()
        elif sys.platform == "darwin":
            names = _mac_names()
    except (OSError, subprocess.SubprocessError, ValueError) as exc:
        log.info("GPU list unavailable: %s", exc)
    adapters = []
    for name in names:
        if "basic" in name.lower() and "microsoft" in name.lower():
            continue  # Microsoft Basic Display Adapter: no encoder
        vendor, kind = classify(name)
        adapters.append(GpuAdapter(name=name, vendor=vendor, kind=kind))  # type: ignore[arg-type]
    with _lock:
        _cache = adapters
    log.info("GPUs: %s", [(a.name, a.kind) for a in adapters])
    return adapters


def encoder_device_kind(encoder_kind: str, adapters: list[GpuAdapter]) -> str | None:
    """Which kind of GPU a hardware encoder runs on here (None = unknown / not present)."""
    by_vendor = {"nvenc": "nvidia", "qsv": "intel", "amf": "amd"}
    if encoder_kind == "videotoolbox":
        return "integrated"
    vendor = by_vendor.get(encoder_kind)
    kinds = {a.kind for a in adapters if a.vendor == vendor}
    if not kinds:
        return None
    return "discrete" if "discrete" in kinds else "integrated"
