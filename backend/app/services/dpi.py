"""Keep tray, overlay and worker threads in physical desktop pixels."""

import ctypes
import sys
from functools import cache

PER_MONITOR_V2 = -4
PER_MONITOR = -3


@cache
def _user32():
    api = ctypes.WinDLL("user32", use_last_error=True)
    api.SetThreadDpiAwarenessContext.argtypes = [ctypes.c_void_p]
    api.SetThreadDpiAwarenessContext.restype = ctypes.c_void_p
    if hasattr(api, "SetProcessDpiAwarenessContext"):
        api.SetProcessDpiAwarenessContext.argtypes = [ctypes.c_void_p]
    return api


def initialize() -> None:
    if sys.platform == "win32":
        api = _user32()
        # A manifest or host may already have fixed the process default.
        if hasattr(api, "SetProcessDpiAwarenessContext"):
            api.SetProcessDpiAwarenessContext(PER_MONITOR_V2)
        ensure_thread()


def ensure_thread() -> None:
    if sys.platform == "win32":
        set_context = _user32().SetThreadDpiAwarenessContext
        if not set_context(PER_MONITOR_V2) and not set_context(PER_MONITOR):
            raise ctypes.WinError(ctypes.get_last_error())
