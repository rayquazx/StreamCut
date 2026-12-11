"""Windows power throttling (EcoQoS, the "Efficiency mode" leaf in Task Manager).

Windows may run background processes with EcoQoS: lower clocks and efficiency cores. A child
process inherits a low priority class from its parent, so the engine and every ffmpeg it starts
opt out explicitly: SetProcessInformation(ProcessPowerThrottling) with the control bits set and
the state bits cleared means "never throttle this process". Elsewhere these are no-ops.
"""

from __future__ import annotations

import logging
import sys

log = logging.getLogger(__name__)

_PROCESS_POWER_THROTTLING = 4  # PROCESS_INFORMATION_CLASS.ProcessPowerThrottling
_VERSION = 1
_EXECUTION_SPEED = 0x1
_IGNORE_TIMER_RESOLUTION = 0x4
_SET_INFORMATION = 0x0200
_QUERY_LIMITED_INFORMATION = 0x1000

if sys.platform == "win32":
    import ctypes
    from ctypes import wintypes

    class _State(ctypes.Structure):
        _fields_ = [("Version", wintypes.ULONG), ("ControlMask", wintypes.ULONG), ("StateMask", wintypes.ULONG)]

    _k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    _k32.OpenProcess.restype = wintypes.HANDLE
    _k32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    _k32.CloseHandle.argtypes = [wintypes.HANDLE]
    _k32.SetProcessInformation.restype = wintypes.BOOL
    _k32.SetProcessInformation.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD]
    _k32.GetProcessInformation.restype = wintypes.BOOL
    _k32.GetProcessInformation.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD]


def disable_throttling(pid: int) -> bool:
    """Opt the process out of EcoQoS. False if not Windows or the call failed (logged)."""
    if sys.platform != "win32":
        return False
    handle = _k32.OpenProcess(_SET_INFORMATION | _QUERY_LIMITED_INFORMATION, False, pid)
    if not handle:
        log.debug("power: OpenProcess(%s) failed: %s", pid, ctypes.get_last_error())
        return False
    try:
        state = _State(_VERSION, _EXECUTION_SPEED | _IGNORE_TIMER_RESOLUTION, 0)
        ok = bool(_k32.SetProcessInformation(handle, _PROCESS_POWER_THROTTLING, ctypes.byref(state),
                                             ctypes.sizeof(state)))
        if not ok:
            log.debug("power: SetProcessInformation(%s) failed: %s", pid, ctypes.get_last_error())
        return ok
    finally:
        _k32.CloseHandle(handle)


def throttling_state(pid: int) -> tuple[int, int] | None:
    """(ControlMask, StateMask) of the process; None when unknown. Throttled = state & EXECUTION_SPEED."""
    if sys.platform != "win32":
        return None
    handle = _k32.OpenProcess(_QUERY_LIMITED_INFORMATION, False, pid)
    if not handle:
        return None
    try:
        state = _State(_VERSION, 0, 0)
        if not _k32.GetProcessInformation(handle, _PROCESS_POWER_THROTTLING, ctypes.byref(state),
                                          ctypes.sizeof(state)):
            return None
        return int(state.ControlMask), int(state.StateMask)
    finally:
        _k32.CloseHandle(handle)


def is_throttled(pid: int) -> bool | None:
    state = throttling_state(pid)
    if state is None:
        return None
    control, value = state
    return bool(control & _EXECUTION_SPEED and value & _EXECUTION_SPEED)


def full_speed_opt_out(pid: int) -> bool:
    """Explicitly opted out (control bit set, state bit clear)."""
    state = throttling_state(pid)
    return state is not None and bool(state[0] & _EXECUTION_SPEED) and not state[1] & _EXECUTION_SPEED
