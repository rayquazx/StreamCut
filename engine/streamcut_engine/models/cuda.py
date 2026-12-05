"""CUDA for Whisper (CTranslate2) on NVIDIA GPUs, Windows: cuBLAS downloaded on demand.

CTranslate2's Whisper needs only cuBLAS (cublas64_12 + cublasLt64_12; cuDNN is not used), checked on an
RTX 5070 (Blackwell): ~3.7x faster than CPU int8 once warm. The DLLs come from NVIDIA's pinned PyPI wheel
(catalog entry `cuda-runtime`) and are put on the DLL search path before CTranslate2 loads them.
"""

from __future__ import annotations

import logging
import os
import sys
import threading

from . import CATALOG, is_installed, model_path

log = logging.getLogger(__name__)

RUNTIME_ID = "cuda-runtime"
_lock = threading.Lock()
_added: set[str] = set()
# what the last Whisper load actually used (shown in Settings)
last_used: dict[str, str | None] = {"device": None, "error": None}


def supported() -> bool:
    return sys.platform == "win32" and RUNTIME_ID in CATALOG


def runtime_installed() -> bool:
    return supported() and is_installed(RUNTIME_ID)


def device_count() -> int:
    try:
        import ctranslate2

        return int(ctranslate2.get_cuda_device_count())
    except Exception as exc:  # noqa: BLE001 - no driver / broken install: just no GPU
        log.debug("no CUDA devices: %s", exc)
        return 0


def prepare() -> bool:
    """Put the downloaded cuBLAS on the DLL search path (once). True when it is installed."""
    if not runtime_installed():
        return False
    folder = str(model_path(RUNTIME_ID))
    with _lock:
        if folder not in _added:
            os.add_dll_directory(folder)  # type: ignore[attr-defined]  # Windows only
            os.environ["PATH"] = folder + os.pathsep + os.environ.get("PATH", "")  # LoadLibrary by name
            _added.add(folder)
            log.info("CUDA runtime from %s", folder)
    return True


def want_cuda(device: str) -> bool:
    """auto: GPU + downloaded runtime; cuda: try whenever a GPU is visible (a system CUDA may do)."""
    if device not in ("auto", "cuda"):
        return False
    ready = prepare()
    if device == "auto" and not ready:
        return False
    return device_count() > 0
