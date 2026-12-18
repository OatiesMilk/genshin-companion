from __future__ import annotations

import asyncio
import ctypes
import logging
import sys
import threading
import time
from collections.abc import Awaitable, Callable

logger = logging.getLogger(__name__)

WM_QUIT = 0x0012
WM_HOTKEY = 0x0312
PM_NOREMOVE = 0x0000

MOD_ALT = 0x0001
MOD_CONTROL = 0x0002
MOD_SHIFT = 0x0004
MOD_WIN = 0x0008
MOD_NOREPEAT = 0x4000

_MODIFIER_MAP: dict[str, int] = {
    "ALT": MOD_ALT,
    "CTRL": MOD_CONTROL,
    "CONTROL": MOD_CONTROL,
    "SHIFT": MOD_SHIFT,
    "WIN": MOD_WIN,
    "SUPER": MOD_WIN,
}

_SPECIAL_VK_MAP: dict[str, int] = {
    "PAUSE": 0x13,
    "SPACE": 0x20,
    "PAGEUP": 0x21,
    "PAGEDOWN": 0x22,
    "END": 0x23,
    "HOME": 0x24,
    "PRINTSCREEN": 0x2C,
    "PRINT": 0x2C,
    "INSERT": 0x2D,
    "DELETE": 0x2E,
    "DEL": 0x2E,
}


def parse_hotkey_spec(hotkey: str) -> tuple[int, int]:
    """Parse a hotkey string (e.g. 'F9', 'CTRL+F9', 'ALT+F10') into (modifiers, vk_code)."""
    normalized = hotkey.strip().upper()
    if not normalized:
        raise ValueError("Hotkey string is empty.")

    parts = [part.strip() for part in normalized.split("+") if part.strip()]
    if not parts:
        raise ValueError(f"Invalid hotkey string: {hotkey!r}")

    modifiers = MOD_NOREPEAT
    for mod_token in parts[:-1]:
        mod_flag = _MODIFIER_MAP.get(mod_token)
        if mod_flag is None:
            raise ValueError(f"Unsupported hotkey modifier {mod_token!r} in {hotkey!r}")
        modifiers |= mod_flag

    key_token = parts[-1]
    if key_token.startswith("F") and key_token[1:].isdigit():
        fn_num = int(key_token[1:])
        if 1 <= fn_num <= 24:
            return modifiers, 0x70 + (fn_num - 1)
    if len(key_token) == 1 and ("A" <= key_token <= "Z" or "0" <= key_token <= "9"):
        return modifiers, ord(key_token)
    if key_token in _SPECIAL_VK_MAP:
        return modifiers, _SPECIAL_VK_MAP[key_token]

    raise ValueError(f"Unsupported hotkey key {key_token!r} in {hotkey!r}")


class HotkeyListener:
    """Passive Windows global hotkey listener using Win32 RegisterHotKey (no hooks/injection)."""

    def __init__(
        self,
        hotkey: str,
        on_hotkey: Callable[[], Awaitable[None]] | None,
        loop: asyncio.AbstractEventLoop,
        *,
        debounce_seconds: float = 0.75,
        hotkey_id: int = 1,
    ) -> None:
        self.hotkey = hotkey
        self._on_hotkey = on_hotkey
        self._loop = loop
        self._debounce_seconds = max(0.1, float(debounce_seconds))
        self._hotkey_id = hotkey_id

        self._thread: threading.Thread | None = None
        self._win32_thread_id: int | None = None
        self._ready_event = threading.Event()
        self._stop_requested = threading.Event()
        self._registered = False
        self._last_trigger_ts = 0.0

    @property
    def is_registered(self) -> bool:
        return self._registered

    def bind(self, callback: Callable[[], Awaitable[None]], debounce_seconds: float) -> None:
        """Change the action without releasing the Windows registration."""
        self._on_hotkey = callback
        self._debounce_seconds = debounce_seconds

    def start(self) -> bool:
        if sys.platform != "win32":
            logger.warning(
                "Global hotkey listener skipped on non-Windows platform: %s",
                sys.platform,
            )
            return False

        if self._thread is not None and self._thread.is_alive():
            return self._registered

        try:
            modifiers, vk_code = parse_hotkey_spec(self.hotkey)
        except ValueError as exc:
            logger.warning("Invalid hotkey %r: %s", self.hotkey, exc)
            return False

        self._ready_event.clear()
        self._stop_requested.clear()
        self._registered = False
        self._win32_thread_id = None

        self._thread = threading.Thread(
            target=self._run_message_loop,
            args=(modifiers, vk_code),
            name=f"hotkey-listener-{self._hotkey_id}",
            daemon=True,
        )
        self._thread.start()
        self._ready_event.wait(timeout=2.0)
        return self._registered

    def _run_message_loop(self, modifiers: int, vk_code: int) -> None:
        from ctypes import wintypes

        user32 = ctypes.windll.user32
        kernel32 = ctypes.windll.kernel32
        msg = wintypes.MSG()

        self._win32_thread_id = int(kernel32.GetCurrentThreadId())
        # Force OS message-queue creation on this thread before RegisterHotKey / PostThreadMessageW
        user32.PeekMessageW(ctypes.byref(msg), None, 0, 0, PM_NOREMOVE)

        if not user32.RegisterHotKey(None, self._hotkey_id, modifiers, vk_code):
            err_code = ctypes.GetLastError()
            logger.warning(
                "RegisterHotKey failed for %r (Win32 error %s); continuing without global hotkey.",
                self.hotkey,
                err_code,
            )
            self._registered = False
            self._ready_event.set()
            return

        self._registered = True
        self._ready_event.set()
        logger.info("Registered passive global hotkey %s (id=%d).", self.hotkey, self._hotkey_id)

        try:
            while not self._stop_requested.is_set():
                ret = user32.GetMessageW(ctypes.byref(msg), None, 0, 0)
                if ret <= 0:
                    break
                if msg.message == WM_HOTKEY and msg.wParam == self._hotkey_id:
                    now = time.monotonic()
                    if now - self._last_trigger_ts >= self._debounce_seconds:
                        self._last_trigger_ts = now
                        self._dispatch_callback()
        finally:
            user32.UnregisterHotKey(None, self._hotkey_id)
            self._registered = False
            logger.info("Unregistered global hotkey %s.", self.hotkey)

    def _dispatch_callback(self) -> None:
        callback = self._on_hotkey
        if callback is None or self._loop.is_closed():
            return
        try:
            future = asyncio.run_coroutine_threadsafe(callback(), self._loop)
            future.add_done_callback(self._log_future_exception)
        except RuntimeError as exc:
            logger.debug("Skipped hotkey dispatch because event loop is unavailable: %s", exc)

    @staticmethod
    def _log_future_exception(future: asyncio.Future[None]) -> None:
        if future.cancelled():
            return
        exc = future.exception()
        if exc is not None:
            logger.warning("Unhandled exception in hotkey scan callback: %s", exc)

    def stop(self) -> None:
        self._stop_requested.set()
        if sys.platform == "win32" and self._registered and self._win32_thread_id is not None:
            try:
                ctypes.windll.user32.PostThreadMessageW(
                    self._win32_thread_id,
                    WM_QUIT,
                    0,
                    0,
                )
            except Exception as exc:
                logger.debug("PostThreadMessageW(WM_QUIT) failed: %s", exc)

        if self._thread is not None:
            self._thread.join(timeout=2.0)
            self._thread = None
        self._win32_thread_id = None
        self._registered = False
