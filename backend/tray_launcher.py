"""Silent single-process launcher for Genshin Companion (System Tray + Browser App Mode).

Run via `backend\\.venv\\Scripts\\pythonw.exe backend\\tray_launcher.py` (or `launch_app.vbs`)
for a seamless desktop-app experience with zero terminal windows:
- Serves both the FastAPI backend and the built React frontend on http://127.0.0.1:8000
- Opens a clean borderless Edge/Chrome `--app` window (no URL bar or browser tabs)
- Lives quietly in the Windows System Tray with Open / Quit controls
"""

from __future__ import annotations

import asyncio
import contextlib
import ctypes
import logging
import multiprocessing
import os
import secrets
import shutil
import subprocess
import sys
import threading
import time
import urllib.request
import webbrowser
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import httpx
import pystray
import uvicorn
from PIL import Image, ImageDraw

_IS_FROZEN = bool(getattr(sys, "frozen", False))
_MEIPASS = getattr(sys, "_MEIPASS", None)
BACKEND_DIR = (
    Path(_MEIPASS).resolve()
    if _IS_FROZEN and _MEIPASS
    else Path(__file__).resolve().parent
)
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.config import resolve_app_port  # noqa: E402
from app.paths import (  # noqa: E402
    cleanup_browser_import_temp,
    cleanup_staged_updates,
    ensure_packaged_map_assets,
    get_app_icon_candidates,
    get_user_data_dir,
    is_frozen,
)
from app.services import dpi  # noqa: E402


def _resolve_app_port() -> int:
    return resolve_app_port()


def _should_suppress_browser() -> bool:
    return os.environ.get("GENSHIN_COMPANION_NO_BROWSER", "").strip().lower() in (
        "1",
        "true",
        "yes",
    )


APP_PORT = _resolve_app_port()
APP_URL = f"http://127.0.0.1:{APP_PORT}"
HEALTH_URL = f"{APP_URL}/api/health"
LOG_PATH = get_user_data_dir() / "app.log"
APP_WINDOW_TITLE = "Genshin Companion"
_DESKTOP_ID = ""
_BROWSER_WINDOW_CLASSES = frozenset({"Chrome_WidgetWin_1", "MozillaWindowClass"})
_BROWSER_TITLE_SUFFIXES = (
    "microsoft edge",
    "google chrome",
    "mozilla firefox",
    "brave",
    "opera",
    "vivaldi",
    "chromium",
)
_ERROR_ALREADY_EXISTS = 183
_GW_OWNER = 4
_SW_SHOW = 5
_SW_RESTORE = 9
_SWP_NOMOVE_NOSIZE_SHOW = 0x0043
_WAIT_OBJECT_0 = 0x00000000
_WAIT_ABANDONED = 0x00000080
_WAIT_TIMEOUT = 0x00000102
_WINDOW_OPEN_LOCK_TIMEOUT_S = 5.5
_WINDOW_SPAWN_WAIT_TIMEOUT_S = 4.0
_WINDOW_SPAWN_POLL_INTERVAL_S = 0.1
_WINDOW_OPEN_THREAD_LOCKS: dict[int, threading.Lock] = {}
_WINDOW_OPEN_LOCKS_GUARD = threading.Lock()


def _configure_headless_logging() -> None:
    """Ensure pythonw.exe (where stdout/stderr can be None) logs cleanly to a local file."""
    LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
    if sys.stdout is None or sys.stderr is None:
        log_file = open(LOG_PATH, "a", encoding="utf-8", buffering=1)  # noqa: SIM115
        if sys.stdout is None:
            sys.stdout = log_file
        if sys.stderr is None:
            sys.stderr = log_file
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
        handlers=[logging.FileHandler(LOG_PATH, encoding="utf-8")],
    )


def _is_server_healthy(timeout: float = 0.8) -> bool:
    try:
        with urllib.request.urlopen(HEALTH_URL, timeout=timeout) as resp:
            return resp.status == 200
    except Exception:
        return False


def _request_desktop_activation() -> int:
    if _should_suppress_browser():
        return 0
    try:
        response = httpx.post(
            f"{APP_URL}/api/desktop/activate",
            headers={"X-Genshin-Companion-Action": "api"},
            timeout=12.0,
            trust_env=False,
        )
        response.raise_for_status()
    except httpx.HTTPError as exc:
        logging.warning("Could not activate the running Companion desktop: %s", exc)
        return 1
    return 0


def _find_chromium_browser() -> str | None:
    """Locate Microsoft Edge or Google Chrome on Windows for standalone --app mode."""
    candidates = [
        Path(os.environ.get("PROGRAMFILES(X86)", ""))
        / "Microsoft"
        / "Edge"
        / "Application"
        / "msedge.exe",
        Path(os.environ.get("PROGRAMFILES", ""))
        / "Microsoft"
        / "Edge"
        / "Application"
        / "msedge.exe",
        Path(os.environ.get("PROGRAMFILES", ""))
        / "Google"
        / "Chrome"
        / "Application"
        / "chrome.exe",
        Path(os.environ.get("PROGRAMFILES(X86)", ""))
        / "Google"
        / "Chrome"
        / "Application"
        / "chrome.exe",
        Path(os.environ.get("LOCALAPPDATA", ""))
        / "Google"
        / "Chrome"
        / "Application"
        / "chrome.exe",
    ]
    for path in candidates:
        if path.is_file():
            return str(path)
    for exe in ("msedge.exe", "chrome.exe", "brave.exe"):
        found = shutil.which(exe)
        if found:
            return found
    return None


def _classify_app_window(class_name: str, title: str) -> int:
    """Score a window for existing UI matching (2=app window, 1=browser tab, 0=ignore)."""
    normalized = title.replace("\u200b", "").replace("\ufeff", "").strip()
    if not normalized:
        return 0
    lowered = normalized.casefold()
    app_title_lower = APP_WINDOW_TITLE.casefold()
    if _DESKTOP_ID:
        expected = f"{APP_WINDOW_TITLE} [{_DESKTOP_ID}]"
        return 2 if class_name == "Chrome_WidgetWin_1" and title == expected else 0
    if class_name == "Chrome_WidgetWin_1" and lowered == app_title_lower:
        return 2
    if (
        class_name in _BROWSER_WINDOW_CLASSES
        and lowered.startswith(
            (
                f"{app_title_lower} - ",
                f"{app_title_lower} \u2014 ",
                f"{app_title_lower} \u2013 ",
            )
        )
        and lowered.endswith(_BROWSER_TITLE_SUFFIXES)
    ):
        return 1
    return 0


def _create_user32_client() -> Any:
    """Create a local user32 WinDLL binding with explicit 64-bit-safe signatures."""
    from ctypes import wintypes

    user32 = ctypes.WinDLL("user32", use_last_error=True)
    enum_proc = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

    user32.EnumWindows.argtypes = [enum_proc, wintypes.LPARAM]
    user32.EnumWindows.restype = wintypes.BOOL
    user32.IsWindow.argtypes = [wintypes.HWND]
    user32.IsWindow.restype = wintypes.BOOL
    user32.IsWindowVisible.argtypes = [wintypes.HWND]
    user32.IsWindowVisible.restype = wintypes.BOOL
    user32.GetWindow.argtypes = [wintypes.HWND, wintypes.UINT]
    user32.GetWindow.restype = wintypes.HWND
    user32.GetWindowTextLengthW.argtypes = [wintypes.HWND]
    user32.GetWindowTextLengthW.restype = ctypes.c_int
    user32.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
    user32.GetWindowTextW.restype = ctypes.c_int
    user32.GetClassNameW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
    user32.GetClassNameW.restype = ctypes.c_int
    user32.IsIconic.argtypes = [wintypes.HWND]
    user32.IsIconic.restype = wintypes.BOOL
    user32.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
    user32.ShowWindow.restype = wintypes.BOOL
    user32.BringWindowToTop.argtypes = [wintypes.HWND]
    user32.BringWindowToTop.restype = wintypes.BOOL
    user32.SetForegroundWindow.argtypes = [wintypes.HWND]
    user32.SetForegroundWindow.restype = wintypes.BOOL
    user32.SetWindowPos.argtypes = [
        wintypes.HWND,
        ctypes.c_void_p,
        ctypes.c_int,
        ctypes.c_int,
        ctypes.c_int,
        ctypes.c_int,
        wintypes.UINT,
    ]
    user32.SetWindowPos.restype = wintypes.BOOL
    return user32, enum_proc


def _activate_window(user32: Any, hwnd: int) -> bool:
    """Restore (if minimized) and passively raise/focus only our target app window."""
    if user32.IsIconic(hwnd):
        user32.ShowWindow(hwnd, _SW_RESTORE)
    else:
        user32.ShowWindow(hwnd, _SW_SHOW)
    user32.BringWindowToTop(hwnd)
    focused = bool(user32.SetForegroundWindow(hwnd))
    if not focused and not _DESKTOP_ID and not (
        user32.GetWindowLongW(ctypes.c_void_p(hwnd), -20) & 8
    ):
        # Briefly toggle topmost on our own window only (never AttachThreadInput or synthetic keys).
        user32.SetWindowPos(hwnd, ctypes.c_void_p(-1), 0, 0, 0, 0, _SWP_NOMOVE_NOSIZE_SHOW)
        user32.SetWindowPos(hwnd, ctypes.c_void_p(-2), 0, 0, 0, 0, _SWP_NOMOVE_NOSIZE_SHOW)
        user32.BringWindowToTop(hwnd)
        user32.SetForegroundWindow(hwnd)
    return bool(user32.IsWindow(hwnd))


def _find_existing_app_window() -> int | None:
    """Return the HWND of an already-open Genshin Companion window on Windows, if any."""
    if sys.platform != "win32":
        return None
    dpi.ensure_thread()
    try:
        user32, enum_proc = _create_user32_client()
        best_hwnd: int | None = None
        best_score = 0

        def _enum_callback(hwnd: int, _lparam: int) -> bool:
            nonlocal best_hwnd, best_score
            if not _DESKTOP_ID and not user32.IsWindowVisible(hwnd):
                return True
            if user32.GetWindow(hwnd, _GW_OWNER):
                return True

            class_buf = ctypes.create_unicode_buffer(256)
            class_len = user32.GetClassNameW(hwnd, class_buf, len(class_buf))
            if class_len <= 0:
                return True

            title_len = user32.GetWindowTextLengthW(hwnd)
            if title_len <= 0:
                return True
            title_buf = ctypes.create_unicode_buffer(title_len + 1)
            user32.GetWindowTextW(hwnd, title_buf, len(title_buf))

            score = _classify_app_window(class_buf.value, title_buf.value)
            if score > best_score:
                best_score = score
                best_hwnd = int(hwnd)
                if best_score == 2:
                    return False
            return True

        callback = enum_proc(_enum_callback)
        user32.EnumWindows(callback, 0)
        return best_hwnd
    except Exception:
        return None


def focus_existing_app_window() -> bool:
    """Find and focus an already-open Genshin Companion window on Windows."""
    if sys.platform != "win32":
        return False
    try:
        hwnd = _find_existing_app_window()
        if hwnd is None:
            return False
        user32, _ = _create_user32_client()
        return _activate_window(user32, hwnd)
    except Exception:
        return False


def _wait_for_app_window(
    timeout_s: float = _WINDOW_SPAWN_WAIT_TIMEOUT_S,
    poll_interval_s: float = _WINDOW_SPAWN_POLL_INTERVAL_S,
) -> bool:
    """Wait briefly until a newly spawned app window appears in top-level enumeration."""
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        if _find_existing_app_window() is not None:
            return True
        time.sleep(poll_interval_s)
    return _find_existing_app_window() is not None


@contextlib.contextmanager
def _window_open_lock(
    port: int,
    timeout_s: float = _WINDOW_OPEN_LOCK_TIMEOUT_S,
) -> Iterator[bool]:
    """Serialize focus/spawn across threads and processes per port."""
    with _WINDOW_OPEN_LOCKS_GUARD:
        thread_lock = _WINDOW_OPEN_THREAD_LOCKS.setdefault(port, threading.Lock())

    deadline = time.monotonic() + timeout_s
    if not thread_lock.acquire(timeout=timeout_s):
        yield False
        return

    kernel32 = None
    mutex_handle = None
    mutex_owned = False
    try:
        if sys.platform == "win32":
            try:
                from ctypes import wintypes

                kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
                kernel32.CreateMutexW.argtypes = [
                    wintypes.LPVOID,
                    wintypes.BOOL,
                    wintypes.LPCWSTR,
                ]
                kernel32.CreateMutexW.restype = wintypes.HANDLE
                kernel32.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
                kernel32.WaitForSingleObject.restype = wintypes.DWORD
                kernel32.ReleaseMutex.argtypes = [wintypes.HANDLE]
                kernel32.ReleaseMutex.restype = wintypes.BOOL
                kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
                kernel32.CloseHandle.restype = wintypes.BOOL

                mutex_handle = kernel32.CreateMutexW(
                    None,
                    False,
                    f"Local\\GenshinCompanion_WindowOpen_{port}",
                )
                if mutex_handle:
                    remaining_ms = max(0, int((deadline - time.monotonic()) * 1000))
                    wait_res = kernel32.WaitForSingleObject(mutex_handle, remaining_ms)
                    if wait_res in (_WAIT_OBJECT_0, _WAIT_ABANDONED):
                        mutex_owned = True
                    else:
                        yield False
                        return
            except Exception:
                pass
        yield True
    finally:
        if kernel32 is not None and mutex_handle:
            if mutex_owned:
                with contextlib.suppress(Exception):
                    kernel32.ReleaseMutex(mutex_handle)
            with contextlib.suppress(Exception):
                kernel32.CloseHandle(mutex_handle)
        thread_lock.release()


def _shutdown_event_name(pid: int | None = None) -> str:
    """Return the per-PID named Windows Event name used for orderly installer shutdown."""
    target_pid = os.getpid() if pid is None else pid
    return f"Local\\GenshinCompanion_Shutdown_PID_{target_pid}"


def _start_shutdown_event_listener(on_shutdown: Callable[[], None]) -> Callable[[], None]:
    """Listen for an orderly per-PID Windows shutdown signal and return a cleanup callback."""
    if sys.platform != "win32":
        return lambda: None
    try:
        from ctypes import wintypes

        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.CreateEventW.argtypes = [
            wintypes.LPVOID,
            wintypes.BOOL,
            wintypes.BOOL,
            wintypes.LPCWSTR,
        ]
        kernel32.CreateEventW.restype = wintypes.HANDLE
        kernel32.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
        kernel32.WaitForSingleObject.restype = wintypes.DWORD
        kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
        kernel32.CloseHandle.restype = wintypes.BOOL

        event_handle = kernel32.CreateEventW(None, True, False, _shutdown_event_name())
        if not event_handle:
            return lambda: None

        stop_flag = threading.Event()

        def _wait_loop() -> None:
            while not stop_flag.is_set():
                wait_res = kernel32.WaitForSingleObject(event_handle, 200)
                if wait_res == _WAIT_OBJECT_0:
                    if not stop_flag.is_set():
                        on_shutdown()
                    return

        listener = threading.Thread(target=_wait_loop, name="shutdown-listener", daemon=True)
        listener.start()

        def _cleanup() -> None:
            stop_flag.set()
            listener.join(timeout=1.0)
            with contextlib.suppress(Exception):
                kernel32.CloseHandle(event_handle)

        return _cleanup
    except Exception:
        return lambda: None


def _acquire_instance_mutex(port: int) -> tuple[int | None, bool]:
    """Acquire a per-port Windows Named Mutex so simultaneous launches stay single-instance."""
    if sys.platform != "win32":
        return (None, True)
    try:
        from ctypes import wintypes

        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.CreateMutexW.argtypes = [wintypes.LPVOID, wintypes.BOOL, wintypes.LPCWSTR]
        kernel32.CreateMutexW.restype = wintypes.HANDLE
        kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
        kernel32.CloseHandle.restype = wintypes.BOOL

        handle = kernel32.CreateMutexW(None, False, f"Local\\GenshinCompanion_{port}")
        if not handle:
            return (None, True)
        if ctypes.get_last_error() == _ERROR_ALREADY_EXISTS:
            kernel32.CloseHandle(handle)
            return (None, False)
        return (int(handle), True)
    except Exception:
        return (None, True)


def _release_instance_mutex(handle: int | None) -> None:
    """Release the Windows Named Mutex acquired at startup."""
    if sys.platform != "win32" or handle is None:
        return
    try:
        from ctypes import wintypes

        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
        kernel32.CloseHandle.restype = wintypes.BOOL
        kernel32.CloseHandle(wintypes.HANDLE(handle))
    except Exception:
        pass


def open_app_window(*, managed_only: bool = False) -> bool:
    """Focus an existing Genshin Companion window, or open a clean standalone app window."""
    if _should_suppress_browser() or (managed_only and not _DESKTOP_ID):
        return False
    with _window_open_lock(APP_PORT) as acquired:
        if not acquired:
            return focus_existing_app_window()
        if focus_existing_app_window():
            return True
        launched = False
        browser = _find_chromium_browser()
        if browser:
            try:
                target = APP_URL
                if _DESKTOP_ID:
                    target += f"/#desktop={_DESKTOP_ID}"
                subprocess.Popen(
                    [
                        browser,
                        f"--app={target}",
                        "--window-size=1600,900",
                    ],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                )
                launched = True
            except Exception:
                pass
        if not launched and not managed_only:
            launched = bool(webbrowser.open(APP_URL))
        return launched and _wait_for_app_window()


def _register_desktop_owner(state: Any) -> None:
    global _DESKTOP_ID
    _DESKTOP_ID = secrets.token_hex(8)
    state.desktop_id = _DESKTOP_ID
    state.activate_desktop = lambda: open_app_window(managed_only=True)


def _build_tray_icon_image() -> Image.Image:
    """Load the crisp anti-aliased Genshin Companion app icon (with 4x supersampled fallback)."""
    for candidate in get_app_icon_candidates():
        if candidate.is_file():
            try:
                return Image.open(candidate).convert("RGBA").resize(
                    (64, 64), Image.Resampling.LANCZOS
                )
            except Exception:
                pass

    # Supersampled fallback matching the Graphite + Slate Blue compass star icon
    s = 256
    img = Image.new("RGBA", (s, s), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    draw.rounded_rectangle(
        (12, 12, s - 12, s - 12),
        radius=56,
        fill=(17, 17, 19, 255),
        outline=(48, 48, 54, 255),
        width=8,
    )
    cx, cy = s // 2, s // 2
    star = [
        (cx, 44),
        (cx + 20, cy - 20),
        (s - 44, cy),
        (cx + 20, cy + 20),
        (cx, s - 44),
        (cx - 20, cy + 20),
        (44, cy),
        (cx - 20, cy - 20),
    ]
    draw.polygon(star, fill=(250, 250, 250, 255))
    draw.polygon(
        [(cx, cy - 25), (cx + 25, cy), (cx, cy + 25), (cx - 25, cy)],
        fill=(59, 130, 246, 255),
    )
    return img.resize((64, 64), Image.Resampling.LANCZOS)


def main() -> int:
    multiprocessing.freeze_support()
    dpi.initialize()
    _configure_headless_logging()
    if not is_frozen():
        os.chdir(BACKEND_DIR)

    if _is_server_healthy():
        return _request_desktop_activation()

    mutex_handle, acquired = _acquire_instance_mutex(APP_PORT)
    if not acquired:
        # The owner opens its own window once server warmup finishes.
        if _is_server_healthy():
            return _request_desktop_activation()
        return 0

    try:
        if is_frozen():
            ensure_packaged_map_assets()
            cleanup_staged_updates()
            cleanup_browser_import_temp()

        from app.main import app as fastapi_app

        if sys.platform == "win32" and not _should_suppress_browser():
            _register_desktop_owner(fastapi_app.state)

        config = uvicorn.Config(
            fastapi_app,
            host="127.0.0.1",
            port=APP_PORT,
            log_level="warning",
            access_log=False,
            log_config=None,
        )
        server = uvicorn.Server(config)
        server.install_signal_handlers = lambda: None  # type: ignore[method-assign]

        server_thread = threading.Thread(target=server.run, name="uvicorn-server", daemon=True)
        server_thread.start()

        # Wait up to 20s for FastAPI + RapidOCR warmup to become ready, then open the app window
        def _wait_and_open() -> None:
            deadline = time.monotonic() + 20.0
            while time.monotonic() < deadline:
                if _is_server_healthy():
                    open_app_window()
                    return
                time.sleep(0.35)
            open_app_window()

        threading.Thread(target=_wait_and_open, name="open-window", daemon=True).start()

        def _on_open(icon: pystray.Icon, item: pystray.MenuItem) -> None:
            del icon, item
            threading.Thread(target=open_app_window, name="tray-open", daemon=True).start()

        def _on_open_browser(icon: pystray.Icon, item: pystray.MenuItem) -> None:
            del icon, item
            webbrowser.open(APP_URL)

        async def _change_overlay(pop: bool) -> None:
            state = fastapi_app.state
            if pop:
                await state.overlay.toggle()
                return
            async with httpx.AsyncClient(
                transport=httpx.ASGITransport(app=fastapi_app), base_url=APP_URL
            ) as client:
                result = await client.put(
                    "/api/settings",
                    json={"overlay_enabled": not state.settings.OVERLAY_ENABLED},
                    headers={"X-Genshin-Companion-Action": "api"},
                )
                if result.is_error:
                    tray_icon.notify(str(result.json().get("detail", "Overlay unavailable.")))
                elif state.overlay.error:
                    tray_icon.notify(state.overlay.error)
                tray_icon.update_menu()

        def _overlay_action(pop: bool) -> None:
            loop = getattr(fastapi_app.state, "loop", None)
            if loop and loop.is_running():
                asyncio.run_coroutine_threadsafe(_change_overlay(pop), loop)

        def _on_quit(icon: pystray.Icon, item: pystray.MenuItem) -> None:
            del icon, item
            _request_shutdown()

        tray_icon = pystray.Icon(
            "genshin_companion",
            _build_tray_icon_image(),
            "Genshin Companion (Running)",
            menu=pystray.Menu(
                pystray.MenuItem("Open Genshin Companion", _on_open, default=True),
                pystray.MenuItem("Open in Browser Tab", _on_open_browser),
                pystray.Menu.SEPARATOR,
                pystray.MenuItem(
                    "Overlay Mode", lambda: _overlay_action(False),
                    checked=lambda _: bool(getattr(fastapi_app.state, "settings", None)
                                           and fastapi_app.state.settings.OVERLAY_ENABLED),
                ),
                pystray.MenuItem("Pop / Hide Overlay", lambda: _overlay_action(True)),
                pystray.Menu.SEPARATOR,
                pystray.MenuItem("Quit", _on_quit),
            ),
        )

        def _request_shutdown() -> None:
            server.should_exit = True
            tray_icon.stop()

        stop_shutdown_listener = _start_shutdown_event_listener(_request_shutdown)
        try:
            tray_icon.run()
        finally:
            stop_shutdown_listener()
        server.should_exit = True
        server_thread.join(timeout=5.0)
        return 0
    finally:
        _release_instance_mutex(mutex_handle)


if __name__ == "__main__":
    raise SystemExit(main())
