"""Passive Advanced Color detection and 8-bit capture compensation."""

import ctypes as ct
import sys
import time
from functools import lru_cache

import cv2
import mss
import numpy as np

from app.config import HdrMode
from app.services import dpi

U32 = ct.c_uint32


class _Luid(ct.Structure):
    _fields_ = [("low", U32), ("high", ct.c_int32)]


class _Source(ct.Structure):
    _fields_ = [("adapter", _Luid), ("id", U32), ("mode", U32), ("flags", U32)]


class _Target(ct.Structure):
    _fields_ = [("adapter", _Luid), ("id", U32), ("remaining", U32 * 9)]


class _Path(ct.Structure):
    _fields_ = [("source", _Source), ("target", _Target), ("flags", U32)]


class _Mode(ct.Structure):
    # The mode union is sized by its largest member, DISPLAYCONFIG_VIDEO_SIGNAL_INFO.
    _fields_ = [
        ("kind", U32),
        ("id", U32),
        ("adapter", _Luid),
        ("width", U32),
        ("height", U32),
        ("format", U32),
        ("left", ct.c_int32),
        ("top", ct.c_int32),
        ("padding", U32 * 7),
    ]


class _AdvancedColor(ct.Structure):
    _fields_ = [
        ("kind", U32),
        ("size", U32),
        ("adapter", _Luid),
        ("id", U32),
        ("flags", U32),
        ("encoding", U32),
        ("bits", U32),
    ]


def _query_color(x: int, y: int) -> bool:
    api = ct.WinDLL("user32")
    n, m = U32(), U32()
    active_paths = 2
    if api.GetDisplayConfigBufferSizes(active_paths, ct.byref(n), ct.byref(m)):
        return False
    paths, modes = (_Path * n.value)(), (_Mode * m.value)()
    if api.QueryDisplayConfig(active_paths, ct.byref(n), paths, ct.byref(m), modes, None):
        return False
    for path in paths[: n.value]:
        if path.source.mode >= m.value:
            continue
        mode = modes[path.source.mode]
        if mode.kind != 1 or not (
            mode.left <= x < mode.left + mode.width and mode.top <= y < mode.top + mode.height
        ):
            continue
        # DISPLAYCONFIG_DEVICE_INFO_GET_ADVANCED_COLOR_INFO, advancedColorEnabled bit.
        info = _AdvancedColor(9, ct.sizeof(_AdvancedColor), path.target.adapter, path.target.id)
        if api.DisplayConfigGetDeviceInfo(ct.byref(info)) == 0:
            return bool(info.flags & 2)
    return False


@lru_cache(maxsize=16)
def _detect(index: int, interval: int) -> bool:
    from app.services.minimap_cv import _find_genshin_client_rect

    try:
        dpi.ensure_thread()
        region = _find_genshin_client_rect()
        if region is None:
            with mss.mss() as capture:
                monitors = capture.monitors
                region = monitors[index if 1 <= index < len(monitors) else 1]
        return _query_color(
            region["left"] + region["width"] // 2, region["top"] + region["height"] // 2
        )
    except Exception:
        return False


def active(mode: HdrMode, index: int) -> bool:
    if mode != "auto":
        return mode == "on"
    return sys.platform == "win32" and _detect(index, int(time.monotonic() // 5))


def compensate(frame: np.ndarray, mode: HdrMode, index: int) -> np.ndarray:
    if not active(mode, index):
        return frame
    # Use one shared curve for BGR to preserve UI colors and a soft shoulder above 80%.
    sample = frame[:: max(1, frame.shape[0] // 160), :: max(1, frame.shape[1] // 256)]
    low, high = np.percentile(sample, (1, 99.5))
    if high - low < 12:
        return frame
    t = (np.arange(256) - low) / max(64, high - low)
    lut = np.where(t < 0.8, 8 + 250 * t, 208 + 47 * (1 - np.exp(-5.32 * np.maximum(0, t - 0.8))))
    return cv2.LUT(frame, np.clip(lut, 0, 255).astype(np.uint8))
