"""Window management for the tray-launched Companion app only."""

from __future__ import annotations

import asyncio
import ctypes as ct
import json
import logging
import sys
from contextlib import suppress
from ctypes import wintypes as wt
from pathlib import Path

from app.config import Settings
from app.paths import _atomic_write_text, get_user_data_dir
from app.services import dpi
from app.services.hotkey import HotkeyListener

logger = logging.getLogger(__name__)
Rect = tuple[int, int, int, int]
GWL_EXSTYLE = -20
WS_EX_LAYERED = 0x80000
HWND_TOPMOST, HWND_NOTOPMOST = -1, -2
SW_HIDE, SW_SHOWNOACTIVATE, SW_RESTORE, SW_MAXIMIZE = 0, 4, 9, 3
SWP_NOACTIVATE = 0x10
DOCK_VERSION = 1


def overlaps(a: Rect, b: Rect) -> bool:
    return max(a[0], b[0]) < min(a[2], b[2]) and max(a[1], b[1]) < min(a[3], b[3])


def clamp_opacity(percent: int) -> int:
    return max(75, min(100, percent))


def dock_rect(work: Rect, saved: Rect | None) -> Rect:
    lft, top, right, bottom = work
    w = min(right - lft, max(520, saved[2] - saved[0] if saved else 640))
    h = min(bottom - top, max(420, saved[3] - saved[1] if saved else 520))
    x = max(lft, min(right - w, saved[0] if saved else right - w - 16))
    y = max(top, min(bottom - h, saved[1] if saved else bottom - h - 16))
    return x, y, x + w, y + h


class _MonitorInfo(ct.Structure):
    _fields_ = [("size", wt.DWORD), ("monitor", wt.RECT), ("work", wt.RECT), ("flags", wt.DWORD)]


class CompanionWindow:
    def __init__(self, token: str):
        self.title = f"Genshin Companion [{token}]"
        api = self.api = ct.WinDLL("user32", use_last_error=True)
        hwnd, integer = wt.HWND, ct.c_int
        api.FindWindowW.argtypes = [wt.LPCWSTR, wt.LPCWSTR]
        api.FindWindowW.restype = hwnd
        api.GetWindow.argtypes = [hwnd, wt.UINT]
        api.GetWindow.restype = hwnd
        for name in ("IsWindowVisible", "IsIconic", "IsZoomed"):
            getattr(api, name).argtypes = [hwnd]
        api.GetWindowRect.argtypes = [hwnd, ct.POINTER(wt.RECT)]
        api.GetWindowLongW.argtypes = [hwnd, integer]
        api.SetWindowLongW.argtypes = [hwnd, integer, wt.LONG]
        api.SetLayeredWindowAttributes.argtypes = [hwnd, wt.DWORD, wt.BYTE, wt.DWORD]
        api.SetWindowPos.argtypes = [hwnd, hwnd, integer, integer, integer, integer, wt.UINT]
        api.ShowWindow.argtypes = [hwnd, integer]
        api.MonitorFromRect.argtypes = [ct.POINTER(wt.RECT), wt.DWORD]
        api.MonitorFromRect.restype = wt.HANDLE
        api.GetMonitorInfoW.argtypes = [wt.HANDLE, ct.POINTER(_MonitorInfo)]

    def find(self) -> int | None:
        dpi.ensure_thread()
        handle = self.api.FindWindowW("Chrome_WidgetWin_1", self.title)
        if handle and not self.api.GetWindow(handle, 4):
            return handle
        return None

    def rect(self, handle: int) -> Rect | None:
        box = wt.RECT()
        if self.api.GetWindowRect(handle, ct.byref(box)):
            return box.left, box.top, box.right, box.bottom
        return None

    def visible(self, handle: int) -> bool:
        return bool(self.api.IsWindowVisible(handle) and not self.api.IsIconic(handle))

    def work_area(self, rect: Rect) -> Rect:
        monitor = self.api.MonitorFromRect(ct.byref(wt.RECT(*rect)), 2)
        info = _MonitorInfo(ct.sizeof(_MonitorInfo))
        if not self.api.GetMonitorInfoW(monitor, ct.byref(info)):
            raise ct.WinError(ct.get_last_error())
        r = info.work
        return r.left, r.top, r.right, r.bottom

    def position(self, handle: int, topmost: bool, rect: Rect):
        x, y, right, bottom = rect
        order = HWND_TOPMOST if topmost else HWND_NOTOPMOST
        if not self.api.SetWindowPos(handle, order, x, y, right - x, bottom - y, SWP_NOACTIVATE):
            raise ct.WinError(ct.get_last_error())

    def opacity(self, handle: int, percent: int, *, restore: bool = False):
        style = self.api.GetWindowLongW(handle, GWL_EXSTYLE)
        layered = style & WS_EX_LAYERED
        if restore:
            if layered:
                self.api.SetLayeredWindowAttributes(handle, 0, 255, 2)
                self.api.SetWindowLongW(handle, GWL_EXSTYLE, style & ~WS_EX_LAYERED)
            return
        if not layered:
            self.api.SetWindowLongW(handle, GWL_EXSTYLE, style | WS_EX_LAYERED)
        alpha = round(clamp_opacity(percent) * 255 / 100)
        if not self.api.SetLayeredWindowAttributes(handle, 0, alpha, 2):
            raise ct.WinError(ct.get_last_error())


class OverlayController:
    """Serialize tray, preferences and hotkey changes on the FastAPI loop."""

    def __init__(self, token: str, settings: Settings):
        self.window = (
            CompanionWindow(token)
            if token and sys.platform == "win32" and not settings.MOCK_MODE
            else None
        )
        self.handle: int | None = None
        self.original: Rect | None = None
        self.maximized = False
        self.was_layered = False
        self.listener: HotkeyListener | None = None
        self.opacity: int | None = None
        self.error: str | None = None
        self.path: Path = get_user_data_dir() / "overlay-rect.json"
        self.saved: Rect | None = None
        if self.window:
            dpi.ensure_thread()
            try:
                data = json.loads(self.path.read_text(encoding="utf-8"))
                rect = data.get("physical_rect") if isinstance(data, dict) else None
                if (
                    isinstance(rect, list)
                    and data.get("version") == DOCK_VERSION
                    and len(rect) == 4
                    and all(type(x) is int and abs(x) < 100000 for x in rect)
                    and rect[0] < rect[2] and rect[1] < rect[3]
                ):
                    self.saved = tuple(rect)
            except (ValueError, OSError):
                pass

    @property
    def active(self) -> bool:
        return self.handle is not None

    def visible_rect(self) -> Rect | None:
        win, handle = self.window, self.handle
        if win and handle and win.find() == handle and win.visible(handle):
            return win.rect(handle)
        return None

    def remember(self):
        win, handle = self.window, self.handle
        if not win or not handle or win.api.IsZoomed(handle):
            return
        rect = self.visible_rect()
        if rect and rect != self.saved:
            self.saved = rect
            try:
                data = {"version": DOCK_VERSION, "physical_rect": rect}
                _atomic_write_text(self.path, json.dumps(data))
            except OSError:
                logger.warning("Could not save the Companion window position.")

    async def toggle(self):
        win, handle = self.window, self.handle
        if not win or not handle or win.find() != handle:
            return
        if win.visible(handle):
            self.remember()
            win.api.ShowWindow(handle, SW_HIDE)
        else:
            win.api.ShowWindow(
                handle, SW_RESTORE if win.api.IsIconic(handle) else SW_SHOWNOACTIVATE
            )

    def _restore_window(self):
        win, handle = self.window, self.handle
        if win and handle and self.original and win.find() == handle:
            self.remember()
            win.api.ShowWindow(handle, SW_RESTORE)
            with suppress(OSError):
                win.opacity(handle, 100, restore=not self.was_layered)
            with suppress(OSError):
                win.position(handle, False, self.original)
            if self.maximized:
                win.api.ShowWindow(handle, SW_MAXIMIZE)
        self.handle = None
        self.original = None
        self.opacity = None

    def close(self):
        if self.listener:
            self.listener.stop()
            self.listener = None
        self._restore_window()

    def sync(self, settings: Settings):
        win = self.window
        if not win:
            return
        if settings.MOCK_MODE or not settings.OVERLAY_ENABLED:
            self.close()
            self.error = None
            return
        handle = win.find()
        if settings.OVERLAY_HOTKEY == settings.ARTIFACT_HOTKEY:
            self.close()
            self.error = "Choose different artifact and overlay hotkeys."
            return
        if handle != self.handle:
            self._restore_window()
        if not handle:
            self.close()
            self.error = "Open the standalone Companion window."
            return
        if not self.active:
            self.maximized = bool(win.api.IsZoomed(handle))
            if self.maximized or win.api.IsIconic(handle):
                win.api.ShowWindow(handle, SW_RESTORE)
            original = win.rect(handle)
            if not original:
                return
            style = win.api.GetWindowLongW(handle, GWL_EXSTYLE)
            self.was_layered = bool(style & WS_EX_LAYERED)
            self.original = original
            self.handle = handle
            work = win.work_area(self.saved or original)
            win.position(handle, True, dock_rect(work, self.saved))
        if self.opacity != settings.OVERLAY_OPACITY:
            win.opacity(handle, settings.OVERLAY_OPACITY)
            self.opacity = settings.OVERLAY_OPACITY
        key = settings.OVERLAY_HOTKEY
        if self.listener and self.listener.hotkey != key:
            self.listener.stop()
            self.listener = None
        if not self.listener:
            self.listener = HotkeyListener(
                key, self.toggle, asyncio.get_running_loop(), hotkey_id=2, debounce_seconds=0.25
            )
            self.listener.start()
        self.error = None if self.listener.is_registered else f"{key} is unavailable. Use the tray."
        self.remember()

    def refresh(self, settings: Settings):
        try:
            self.sync(settings)
        except OSError:
            self.error = "Windows could not apply the overlay."
            self.close()
