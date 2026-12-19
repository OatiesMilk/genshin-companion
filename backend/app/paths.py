"""Centralized path resolution and asset seeding for dev and frozen Windows builds."""

from __future__ import annotations

import contextlib
import os
import shutil
import sys
import tempfile
import threading
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Literal

APP_NAME = "GenshinCompanion"
APP_VERSION = "0.5.1"

# Synchronizes concurrent reads and transactional swaps of Teyvat map assets.
MAP_ASSETS_IO_LOCK = threading.RLock()

_TOP_LEVEL_MAP_FILES = (
    "teyvat.png",
    "teyvat_meta.json",
    "exploration_layers.json",
)
_SUBMAP_BASE_FILES = frozenset({"map.png", "meta.json", "exploration_layers.json"})


def is_frozen() -> bool:
    """Return True when running from a PyInstaller/frozen executable bundle."""
    return bool(getattr(sys, "frozen", False))


def is_portable_install() -> bool:
    """Return True when running from a frozen build with portable.txt next to the exe."""
    return is_frozen() and (Path(sys.executable).resolve().parent / "portable.txt").is_file()


def is_installed_windows_app() -> bool:
    """Return True when running from a frozen Inno Setup Windows installation."""
    if not (sys.platform.startswith("win") and is_frozen()) or is_portable_install():
        return False
    exe_dir = Path(sys.executable).resolve().parent
    return any(exe_dir.glob("unins*.exe"))


def get_install_mode() -> Literal["installed", "portable", "dev"]:
    """Return the active runtime install mode ('installed', 'portable', or 'dev')."""
    if is_installed_windows_app():
        return "installed"
    if is_portable_install():
        return "portable"
    return "dev"


def get_bundle_root() -> Path:
    """Return the read-only bundle root (PyInstaller _MEIPASS or repo root in dev)."""
    if is_frozen():
        meipass = getattr(sys, "_MEIPASS", None)
        if meipass:
            return Path(meipass).resolve()
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parents[2]


def get_backend_dir() -> Path:
    """Return the backend root directory."""
    if is_frozen():
        return get_bundle_root()
    return Path(__file__).resolve().parents[1]


def get_static_data_dir() -> Path:
    """Return the read-only static JSON dataset directory."""
    if is_frozen():
        bundled = get_bundle_root() / "app" / "data"
        if bundled.is_dir():
            return bundled
    return Path(__file__).resolve().parent / "data"


def get_frontend_dist_dir() -> Path:
    """Return the built React frontend dist directory."""
    return get_bundle_root() / "frontend" / "dist"


def get_user_data_dir() -> Path:
    """Return the writable user-data directory (isolated per user in frozen builds)."""
    override = os.environ.get("GENSHIN_COMPANION_DATA_DIR", "").strip()
    if override:
        return Path(override).expanduser()

    if is_frozen():
        exe_dir = Path(sys.executable).resolve().parent
        if (exe_dir / "portable.txt").is_file():
            return exe_dir / "data"

        if sys.platform.startswith("win"):
            local_app_data = os.environ.get("LOCALAPPDATA", "").strip()
            if local_app_data:
                return Path(local_app_data) / APP_NAME
            return Path.home() / "AppData" / "Local" / APP_NAME

        if sys.platform == "darwin":
            return Path.home() / "Library" / "Application Support" / APP_NAME

        xdg_data = os.environ.get("XDG_DATA_HOME", "").strip()
        if xdg_data:
            return Path(xdg_data) / APP_NAME
        return Path.home() / ".local" / "share" / APP_NAME

    return get_backend_dir() / "data" / "user"


def get_env_file_path() -> Path:
    """Return the active .env configuration path."""
    if is_frozen() or os.environ.get("GENSHIN_COMPANION_DATA_DIR", "").strip():
        return get_user_data_dir() / ".env"
    return get_bundle_root() / ".env"


def get_env_files() -> tuple[str, ...]:
    """Return ordered .env files for Settings loading (strictly isolated when packaged)."""
    if is_frozen() or os.environ.get("GENSHIN_COMPANION_DATA_DIR", "").strip():
        return (str(get_env_file_path()),)
    return (str(get_env_file_path()), str(get_backend_dir() / ".env"))


def get_map_user_dir() -> Path:
    """Return the writable map data & tile cache directory."""
    return get_user_data_dir() / "map"


def get_updates_dir() -> Path:
    """Return the staging directory for verified in-app update installers."""
    return get_user_data_dir() / "updates"


def get_browser_import_temp_dir() -> Path:
    """Return the private staging directory for locked browser SQLite imports."""
    return get_user_data_dir() / "tmp_browser_import"


def cleanup_browser_import_temp(temp_dir: Path | None = None) -> int:
    """Remove leftover browser cookie temp staging directories/files on startup."""
    target_dir = temp_dir or get_browser_import_temp_dir()
    if not target_dir.is_dir():
        return 0
    removed = 0
    for child in target_dir.iterdir():
        try:
            if child.is_dir():
                shutil.rmtree(child)
            else:
                child.unlink()
            removed += 1
        except OSError:
            pass
    return removed


def cleanup_staged_updates(updates_dir: Path | None = None) -> int:
    """Remove leftover staged update installers/part files on startup."""
    target_dir = updates_dir or get_updates_dir()
    if not target_dir.is_dir():
        return 0
    removed = 0
    for pattern in ("*.exe", "*.part"):
        for candidate in target_dir.glob(pattern):
            if candidate.is_file():
                try:
                    candidate.unlink()
                    removed += 1
                except OSError:
                    pass
    return removed


def get_bundled_map_dir() -> Path:
    """Return the read-only packaged map assets directory."""
    if is_frozen():
        return get_bundle_root() / "map_assets"
    return get_backend_dir() / "data" / "user" / "map"


def get_app_icon_candidates() -> tuple[Path, ...]:
    """Return ordered candidate icon paths for the tray/window icon."""
    bundle_root = get_bundle_root()
    return (
        get_frontend_dist_dir() / "icon-192.png",
        bundle_root / "frontend" / "public" / "icon-192.png",
        bundle_root / "app_icon.ico",
        get_user_data_dir() / "app_icon.ico",
    )


@contextlib.contextmanager
def _seed_dir_lock(dst_root: Path) -> Iterator[None]:
    """Serialize packaged map seeding across concurrent launcher processes/threads."""
    dst_root.mkdir(parents=True, exist_ok=True)
    lock_path = dst_root / ".seed.lock"
    lock_file = open(lock_path, "a+b")  # noqa: SIM115
    try:
        if sys.platform.startswith("win"):
            import msvcrt

            deadline = time.monotonic() + 30.0
            while True:
                try:
                    lock_file.seek(0)
                    msvcrt.locking(lock_file.fileno(), msvcrt.LK_NBLCK, 1)
                    break
                except OSError:
                    if time.monotonic() >= deadline:
                        raise TimeoutError(
                            f"Timed out waiting for map seed lock at {lock_path}"
                        ) from None
                    time.sleep(0.02)
            try:
                yield
            finally:
                with contextlib.suppress(OSError):
                    lock_file.seek(0)
                    msvcrt.locking(lock_file.fileno(), msvcrt.LK_UNLCK, 1)
        else:
            import fcntl

            fcntl.flock(lock_file.fileno(), fcntl.LOCK_EX)
            try:
                yield
            finally:
                with contextlib.suppress(OSError):
                    fcntl.flock(lock_file.fileno(), fcntl.LOCK_UN)
    finally:
        lock_file.close()


def _replace_with_retry(src_tmp: Path, dst: Path) -> None:
    """Atomically replace dst with src_tmp, retrying transient Windows file locks."""
    for attempt in range(10):
        try:
            src_tmp.replace(dst)
            return
        except PermissionError:
            if attempt == 9:
                raise
            time.sleep(0.03)


def _atomic_copy_file(src_file: Path, dst_file: Path) -> None:
    dst_file.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(
        dir=dst_file.parent,
        prefix=f".{dst_file.name}.",
        suffix=".tmp",
    )
    os.close(fd)
    tmp_path = Path(tmp_name)
    try:
        shutil.copy2(src_file, tmp_path)
        _replace_with_retry(tmp_path, dst_file)
    except Exception:
        with contextlib.suppress(OSError):
            tmp_path.unlink(missing_ok=True)
        raise


def _atomic_write_text(dst_file: Path, content: str) -> None:
    dst_file.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(
        mode="w",
        encoding="utf-8",
        dir=dst_file.parent,
        prefix=f".{dst_file.name}.",
        suffix=".tmp",
        delete=False,
    ) as tmp_f:
        tmp_path = Path(tmp_f.name)
        tmp_f.write(content)
    try:
        _replace_with_retry(tmp_path, dst_file)
    except Exception:
        with contextlib.suppress(OSError):
            tmp_path.unlink(missing_ok=True)
        raise


def ensure_packaged_map_assets(
    bundled_dir: Path | None = None,
    user_map_dir: Path | None = None,
    *,
    app_version: str = APP_VERSION,
) -> int:
    """Seed or upgrade bundled static map assets without overwriting user tile caches."""
    src_root = get_bundled_map_dir() if bundled_dir is None else bundled_dir
    dst_root = get_map_user_dir() if user_map_dir is None else user_map_dir

    if not src_root.is_dir():
        return 0

    try:
        if src_root.resolve() == dst_root.resolve():
            return 0
    except OSError:
        pass

    candidates: list[Path] = []
    for fname in _TOP_LEVEL_MAP_FILES:
        src_file = src_root / fname
        if src_file.is_file():
            candidates.append(Path(fname))

    submaps_dir = src_root / "submaps"
    if submaps_dir.is_dir():
        for src_file in submaps_dir.glob("*/*"):
            if src_file.is_file() and src_file.name in _SUBMAP_BASE_FILES:
                candidates.append(src_file.relative_to(src_root))

    floors_json = src_root / "underground" / "floors.json"
    if floors_json.is_file():
        candidates.append(Path("underground") / "floors.json")

    with _seed_dir_lock(dst_root):
        stamp_path = dst_root / ".bundled_version"
        existing_stamp = ""
        try:
            if stamp_path.is_file():
                existing_stamp = stamp_path.read_text(encoding="utf-8").strip()
        except (OSError, UnicodeError):
            existing_stamp = ""

        version_changed = existing_stamp != app_version

        copied = 0
        for rel_path in candidates:
            src_file = src_root / rel_path
            dst_file = dst_root / rel_path
            if version_changed or not dst_file.is_file():
                _atomic_copy_file(src_file, dst_file)
                copied += 1

        if version_changed:
            _atomic_write_text(stamp_path, app_version)

        return copied
