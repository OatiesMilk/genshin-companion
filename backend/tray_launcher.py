"""Silent single-process launcher for Genshin Companion (System Tray + Browser App Mode).

Run via `backend\\.venv\\Scripts\\pythonw.exe backend\\tray_launcher.py` (or `launch_app.vbs`)
for a seamless desktop-app experience with zero terminal windows:
- Serves both the FastAPI backend and the built React frontend on http://127.0.0.1:8000
- Opens a clean borderless Edge/Chrome `--app` window (no URL bar or browser tabs)
- Lives quietly in the Windows System Tray with Open / Quit controls
"""

from __future__ import annotations

import logging
import multiprocessing
import os
import shutil
import subprocess
import sys
import threading
import time
import urllib.request
import webbrowser
from pathlib import Path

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

from app.paths import (  # noqa: E402
    ensure_packaged_map_assets,
    get_app_icon_candidates,
    get_user_data_dir,
    is_frozen,
)


def _resolve_app_port() -> int:
    raw = os.environ.get("GENSHIN_COMPANION_PORT", "").strip()
    if raw:
        try:
            port = int(raw)
            if 1024 <= port <= 65535:
                return port
        except ValueError:
            pass
    return 8000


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


def open_app_window() -> None:
    """Open Genshin Companion in a clean standalone app window (Edge/Chrome --app mode)."""
    if _should_suppress_browser():
        return
    browser = _find_chromium_browser()
    if browser:
        try:
            subprocess.Popen(
                [
                    browser,
                    f"--app={APP_URL}",
                    "--window-size=1600,900",
                ],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            return
        except Exception:
            pass
    webbrowser.open(APP_URL)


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
    _configure_headless_logging()
    if not is_frozen():
        os.chdir(BACKEND_DIR)

    # If already running, just pop open the app window and exit
    if _is_server_healthy():
        open_app_window()
        return 0

    if is_frozen():
        ensure_packaged_map_assets()

    from app.main import app as fastapi_app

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
        open_app_window()

    def _on_open_browser(icon: pystray.Icon, item: pystray.MenuItem) -> None:
        del icon, item
        webbrowser.open(APP_URL)

    def _on_quit(icon: pystray.Icon, item: pystray.MenuItem) -> None:
        del item
        server.should_exit = True
        icon.stop()

    tray_icon = pystray.Icon(
        "genshin_companion",
        _build_tray_icon_image(),
        "Genshin Companion (Running)",
        menu=pystray.Menu(
            pystray.MenuItem("Open Genshin Companion", _on_open, default=True),
            pystray.MenuItem("Open in Browser Tab", _on_open_browser),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem("Quit", _on_quit),
        ),
    )
    tray_icon.run()
    server.should_exit = True
    server_thread.join(timeout=5.0)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
