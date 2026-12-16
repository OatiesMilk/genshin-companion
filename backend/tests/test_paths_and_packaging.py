"""Offline tests for centralized dev vs. frozen/packaged path resolution and seeding."""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
import threading
import webbrowser
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

from app import paths as app_paths
from app.config import _DEFAULT_ENV_FILE_SENTINEL, Settings


def test_dev_mode_paths_preserve_backward_compatibility(monkeypatch) -> None:
    monkeypatch.delattr(sys, "frozen", raising=False)
    monkeypatch.delattr(sys, "_MEIPASS", raising=False)
    monkeypatch.delenv("GENSHIN_COMPANION_DATA_DIR", raising=False)

    assert app_paths.is_frozen() is False
    backend_dir = app_paths.get_backend_dir()
    bundle_root = app_paths.get_bundle_root()
    assert backend_dir.name == "backend"
    assert bundle_root == backend_dir.parent
    assert app_paths.get_user_data_dir() == backend_dir / "data" / "user"
    assert app_paths.get_env_file_path() == bundle_root / ".env"
    assert app_paths.get_env_files() == (
        str(bundle_root / ".env"),
        str(backend_dir / ".env"),
    )
    assert app_paths.get_frontend_dist_dir() == bundle_root / "frontend" / "dist"
    assert app_paths.get_static_data_dir() == backend_dir / "app" / "data"


def test_frozen_windows_and_portable_mode_paths(tmp_path: Path, monkeypatch) -> None:
    bundle_dir = tmp_path / "bundle_meipass"
    exe_dir = tmp_path / "install_dir"
    local_app_data = tmp_path / "LocalAppData"
    (bundle_dir / "app" / "data").mkdir(parents=True)
    exe_dir.mkdir(parents=True)
    local_app_data.mkdir(parents=True)

    exe_path = exe_dir / "GenshinCompanion.exe"
    exe_path.write_bytes(b"")

    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "_MEIPASS", str(bundle_dir), raising=False)
    monkeypatch.setattr(sys, "executable", str(exe_path))
    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setenv("LOCALAPPDATA", str(local_app_data))
    monkeypatch.delenv("GENSHIN_COMPANION_DATA_DIR", raising=False)

    assert app_paths.is_frozen() is True
    assert app_paths.get_bundle_root() == bundle_dir.resolve()
    assert app_paths.get_static_data_dir() == bundle_dir.resolve() / "app" / "data"
    assert app_paths.get_frontend_dist_dir() == bundle_dir.resolve() / "frontend" / "dist"
    assert app_paths.get_bundled_map_dir() == bundle_dir.resolve() / "map_assets"

    expected_user_dir = local_app_data / app_paths.APP_NAME
    assert app_paths.get_user_data_dir() == expected_user_dir
    assert app_paths.get_env_file_path() == expected_user_dir / ".env"
    assert app_paths.get_env_files() == (str(expected_user_dir / ".env"),)
    assert app_paths.get_map_user_dir() == expected_user_dir / "map"
    assert app_paths.get_updates_dir() == expected_user_dir / "updates"
    assert app_paths.is_portable_install() is False
    assert app_paths.is_installed_windows_app() is False
    assert app_paths.get_install_mode() == "dev"

    # Creating unins000.exe next to executable marks it an Inno Setup installation
    uninstaller_exe = exe_dir / "unins000.exe"
    uninstaller_exe.write_bytes(b"")
    assert app_paths.is_installed_windows_app() is True
    assert app_paths.get_install_mode() == "installed"

    # Creating portable.txt next to the executable switches user data & .env to <exe_dir>/data
    portable_marker = exe_dir / "portable.txt"
    portable_marker.write_text("portable\n", encoding="utf-8")
    assert app_paths.is_portable_install() is True
    assert app_paths.is_installed_windows_app() is False
    assert app_paths.get_install_mode() == "portable"
    expected_portable_dir = exe_dir.resolve() / "data"
    assert app_paths.get_user_data_dir() == expected_portable_dir
    assert app_paths.get_env_file_path() == expected_portable_dir / ".env"
    assert app_paths.get_env_files() == (str(expected_portable_dir / ".env"),)

    # Explicit GENSHIN_COMPANION_DATA_DIR overrides both frozen and portable paths
    custom_dir = tmp_path / "custom_data"
    monkeypatch.setenv("GENSHIN_COMPANION_DATA_DIR", str(custom_dir))
    assert app_paths.get_user_data_dir() == custom_dir
    assert app_paths.get_env_file_path() == custom_dir / ".env"
    assert app_paths.get_env_files() == (str(custom_dir / ".env"),)

    # cleanup_staged_updates cleans *.exe and *.part without touching unrelated files
    updates_dir = tmp_path / "updates"
    updates_dir.mkdir()
    (updates_dir / "GenshinCompanion-Setup-0.4.2.exe").write_bytes(b"exe")
    (updates_dir / "partial.part").write_bytes(b"part")
    keep_file = updates_dir / "keep.txt"
    keep_file.write_text("ok", encoding="utf-8")
    assert app_paths.cleanup_staged_updates(updates_dir) == 2
    assert not (updates_dir / "GenshinCompanion-Setup-0.4.2.exe").exists()
    assert not (updates_dir / "partial.part").exists()
    assert keep_file.read_text(encoding="utf-8") == "ok"


def test_ensure_packaged_map_assets_seeds_and_upgrades_without_touching_user_cache(
    tmp_path: Path,
) -> None:
    bundled = tmp_path / "map_assets"
    (bundled / "submaps" / "enkanomiya").mkdir(parents=True)
    (bundled / "underground").mkdir(parents=True)

    (bundled / "teyvat.png").write_bytes(b"teyvat_v1")
    (bundled / "teyvat_meta.json").write_text('{"map_version":"v1"}', encoding="utf-8")
    (bundled / "exploration_layers.json").write_text('{"layers":1}', encoding="utf-8")
    (bundled / "submaps" / "enkanomiya" / "map.png").write_bytes(b"enka_v1")
    (bundled / "submaps" / "enkanomiya" / "meta.json").write_text("{}", encoding="utf-8")
    (bundled / "submaps" / "enkanomiya" / "exploration_layers.json").write_text(
        "{}", encoding="utf-8"
    )
    (bundled / "underground" / "floors.json").write_text('{"floors":1}', encoding="utf-8")

    user_root = tmp_path / "user_data"
    user_map = user_root / "map"
    (user_map / "tiles" / "3").mkdir(parents=True)
    (user_map / "underground" / "images").mkdir(parents=True)
    user_db = user_root / "companion.db"
    user_db.write_bytes(b"user_sqlite_db")
    cached_tile = user_map / "tiles" / "3" / "0_0.png"
    cached_tile.write_bytes(b"cached_tile_bytes")
    cached_ug = user_map / "underground" / "images" / "1.png"
    cached_ug.write_bytes(b"cached_ug_bytes")

    # 1. Initial seed copies all 7 base assets & writes .bundled_version
    copied_v1 = app_paths.ensure_packaged_map_assets(
        bundled, user_map, app_version="0.4.0"
    )
    assert copied_v1 == 7
    assert (user_map / "teyvat.png").read_bytes() == b"teyvat_v1"
    assert (user_map / ".bundled_version").read_text(encoding="utf-8") == "0.4.0"
    assert user_db.read_bytes() == b"user_sqlite_db"
    assert cached_tile.read_bytes() == b"cached_tile_bytes"
    assert cached_ug.read_bytes() == b"cached_ug_bytes"

    # 2. Same app_version is a fast no-op
    assert (
        app_paths.ensure_packaged_map_assets(bundled, user_map, app_version="0.4.0") == 0
    )

    # 3. Bumped app_version refreshes updated bundled base files while keeping user caches intact
    (bundled / "teyvat.png").write_bytes(b"teyvat_v2")
    copied_v2 = app_paths.ensure_packaged_map_assets(
        bundled, user_map, app_version="0.5.0"
    )
    assert copied_v2 == 7
    assert (user_map / "teyvat.png").read_bytes() == b"teyvat_v2"
    assert (user_map / ".bundled_version").read_text(encoding="utf-8") == "0.5.0"
    assert user_db.read_bytes() == b"user_sqlite_db"
    assert cached_tile.read_bytes() == b"cached_tile_bytes"
    assert cached_ug.read_bytes() == b"cached_ug_bytes"

    # 4. Dev-mode no-op when bundled_dir == user_map_dir
    assert app_paths.ensure_packaged_map_assets(bundled, bundled, app_version="0.6.0") == 0


def test_frozen_settings_defaults_and_isolated_dotenv_precedence(
    tmp_path: Path, monkeypatch
) -> None:
    bundle_dir = tmp_path / "bundle_meipass"
    exe_dir = tmp_path / "install_dir"
    local_app_data = tmp_path / "LocalAppData"
    bundle_dir.mkdir(parents=True)
    exe_dir.mkdir(parents=True)
    local_app_data.mkdir(parents=True)

    exe_path = exe_dir / "GenshinCompanion.exe"
    exe_path.write_bytes(b"")

    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "_MEIPASS", str(bundle_dir), raising=False)
    monkeypatch.setattr(sys, "executable", str(exe_path))
    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setenv("LOCALAPPDATA", str(local_app_data))
    monkeypatch.delenv("GENSHIN_COMPANION_DATA_DIR", raising=False)

    for key in ("MOCK_MODE", "MAP_REFERENCE_PATH", "DATABASE_PATH"):
        monkeypatch.setenv(key, "")
        monkeypatch.delenv(key, raising=False)
    # Restore default sentinel overridden by tests/conftest.py for this test
    monkeypatch.setitem(Settings.model_config, "env_file", _DEFAULT_ENV_FILE_SENTINEL)

    user_dir = local_app_data / app_paths.APP_NAME
    user_map = user_dir / "map"
    user_map.mkdir(parents=True)
    user_env = user_dir / ".env"

    # 1. Without teyvat.png or .env: frozen defaults MOCK_MODE=False, MAP_REFERENCE_PATH=""
    s_no_map = Settings()
    assert s_no_map.MOCK_MODE is False
    assert s_no_map.MAP_REFERENCE_PATH == ""
    assert s_no_map.resolved_database_path == str(user_dir / "companion.db")

    # 2. With teyvat.png seeded and no .env: MAP_REFERENCE_PATH defaults to user_map/teyvat.png
    teyvat_png = user_map / "teyvat.png"
    teyvat_png.write_bytes(b"png")
    s_with_map = Settings()
    assert s_with_map.MOCK_MODE is False
    assert str(teyvat_png) == s_with_map.MAP_REFERENCE_PATH

    # 3. Lowercase user .env entries override frozen packaged defaults
    user_env.write_text(
        "mock_mode=true\nmap_reference_path=C:/custom/teyvat.png\n",
        encoding="utf-8",
    )
    s_lowercase = Settings()
    assert s_lowercase.MOCK_MODE is True
    assert s_lowercase.MAP_REFERENCE_PATH == "C:/custom/teyvat.png"

    # 4. Single-quoted keys in user .env also override frozen packaged defaults
    user_env.write_text(
        "'MOCK_MODE'=true\n'MAP_REFERENCE_PATH'='C:/quoted/teyvat.png'\n",
        encoding="utf-8",
    )
    s_quoted = Settings()
    assert s_quoted.MOCK_MODE is True
    assert s_quoted.MAP_REFERENCE_PATH == "C:/quoted/teyvat.png"

    # 5. Stale .env beside bundle/exe must NOT override the isolated user profile
    (bundle_dir / ".env").write_text(
        "MOCK_MODE=false\nDATABASE_PATH=external.db\n",
        encoding="utf-8",
    )
    user_env.write_text("MOCK_MODE=true\n", encoding="utf-8")
    s_isolated = Settings()
    assert s_isolated.MOCK_MODE is True
    assert s_isolated.resolved_database_path == str(user_dir / "companion.db")

    # 6. Process os.environ and explicit init kwargs outrank both .env and frozen defaults
    monkeypatch.setenv("MOCK_MODE", "false")
    monkeypatch.setenv("MAP_REFERENCE_PATH", "C:/env/teyvat.png")
    s_env = Settings()
    assert s_env.MOCK_MODE is False
    assert s_env.MAP_REFERENCE_PATH == "C:/env/teyvat.png"

    s_init = Settings(MOCK_MODE=True, MAP_REFERENCE_PATH="")
    assert s_init.MOCK_MODE is True
    assert s_init.MAP_REFERENCE_PATH == ""


def test_ensure_packaged_map_assets_concurrent_launches_are_safe(
    tmp_path: Path,
) -> None:
    bundled = tmp_path / "map_assets"
    (bundled / "submaps" / "enkanomiya").mkdir(parents=True)
    (bundled / "underground").mkdir(parents=True)
    (bundled / "teyvat.png").write_bytes(b"teyvat_payload" * 128)
    (bundled / "teyvat_meta.json").write_text('{"map_version":"v1"}', encoding="utf-8")
    (bundled / "exploration_layers.json").write_text('{"layers":1}', encoding="utf-8")
    (bundled / "submaps" / "enkanomiya" / "map.png").write_bytes(b"enka_payload")
    (bundled / "underground" / "floors.json").write_text('{"floors":1}', encoding="utf-8")

    for idx in range(12):
        user_map = tmp_path / f"pair_{idx}" / "map"
        barrier = threading.Barrier(2)

        def _seed_worker(target: Path = user_map, gate: threading.Barrier = barrier) -> int:
            gate.wait(timeout=5.0)
            return app_paths.ensure_packaged_map_assets(
                bundled, target, app_version="0.4.0"
            )

        with ThreadPoolExecutor(max_workers=2) as pool:
            fut_a = pool.submit(_seed_worker)
            fut_b = pool.submit(_seed_worker)
            res_a = fut_a.result(timeout=15.0)
            res_b = fut_b.result(timeout=15.0)

        assert sorted((res_a, res_b)) == [0, 5]
        assert (user_map / "teyvat.png").read_bytes() == b"teyvat_payload" * 128
        assert (user_map / "teyvat_meta.json").read_text(encoding="utf-8") == '{"map_version":"v1"}'
        assert (user_map / ".bundled_version").read_text(encoding="utf-8") == "0.4.0"
        assert list(user_map.rglob("*.tmp")) == []
        assert not os.path.exists(user_map / "teyvat.png.tmp")


def test_packaging_files_and_spec_allowlist(monkeypatch) -> None:
    import tray_launcher

    repo_root = app_paths.get_bundle_root()
    spec_file = repo_root / "packaging" / "genshin_companion.spec"
    iss_file = repo_root / "packaging" / "installer.iss"
    ps1_file = repo_root / "packaging" / "build_release.ps1"
    wf_file = repo_root / ".github" / "workflows" / "release-windows.yml"

    for required in (spec_file, iss_file, ps1_file, wf_file):
        assert required.is_file(), f"Missing packaging file: {required}"

    iss_text = iss_file.read_text(encoding="utf-8")
    assert f'#define AppVersion "{app_paths.APP_VERSION}"' in iss_text
    assert "taskkill.exe" not in iss_text
    for expected_iss_token in (
        "UninstallDisplayName",
        "StopInstalledApp",
        "PrepareToInstall",
        "InitializeUninstall",
        "CurUninstallStepChanged",
        "usUninstall",
        "usPostUninstall",
        "Win32_Process",
        "ExecutablePath",
        "Test-TargetUnlocked",
        "FileShare]::None",
        "GenshinCompanion_Shutdown_PID_",
        "Stop-Process -Id",
        "EnsureInstalledAppReadyForRemoval",
        "MB_RETRYCANCEL",
        "DelTree",
        r"{localappdata}\GenshinCompanion",
        "MB_YESNO or MB_DEFBUTTON2",
        "ShouldAutoRelaunchAfterUpdate",
        "AUTOSTART",
        "skipifnotsilent",
    ):
        assert expected_iss_token in iss_text

    spec_text = spec_file.read_text(encoding="utf-8")
    assert "companion.db" not in spec_text.split("datas:", 1)[0] or "never bundle" in spec_text
    assert "map_assets" in spec_text
    assert "rapidocr_onnxruntime" in spec_text

    # Verify launcher port & headless browser suppression helpers
    monkeypatch.delenv("GENSHIN_COMPANION_PORT", raising=False)
    monkeypatch.delenv("GENSHIN_COMPANION_NO_BROWSER", raising=False)
    assert tray_launcher._resolve_app_port() == 8000
    assert tray_launcher._should_suppress_browser() is False

    monkeypatch.setenv("GENSHIN_COMPANION_PORT", "18765")
    monkeypatch.setenv("GENSHIN_COMPANION_NO_BROWSER", "1")
    assert tray_launcher._resolve_app_port() == 18765
    assert tray_launcher._should_suppress_browser() is True

    monkeypatch.setenv("GENSHIN_COMPANION_PORT", "80")
    assert tray_launcher._resolve_app_port() == 8000


def test_map_tile_stitching_uses_seamless_void_background() -> None:
    import numpy as np
    from PIL import Image

    from scripts import fetch_submaps, fetch_teyvat_map

    assert fetch_teyvat_map.MAP_VOID_RGB == (16, 23, 31)
    assert fetch_submaps.MAP_VOID_RGB == (16, 23, 31)

    # Half transparent (0,0,0,0), half opaque land (80,140,90,255)
    tile = Image.new("RGBA", (256, 256), (0, 0, 0, 0))
    arr = np.array(tile)
    arr[128:, :, :] = (80, 140, 90, 255)
    rgba_tile = Image.fromarray(arr, mode="RGBA")

    stitched = fetch_submaps.stitch_submap_image({(0, 0): rgba_tile}, canvas_size=512)
    out = np.array(stitched)

    # Transparent region & missing tiles must composite cleanly to #10171f (16, 23, 31)
    assert tuple(int(c) for c in out[10, 10]) == (16, 23, 31)
    assert tuple(int(c) for c in out[400, 400]) == (16, 23, 31)
    # Opaque land pixels remain untouched
    assert tuple(int(c) for c in out[200, 50]) == (80, 140, 90)
    # Zero pure-black or mismatched #0b101b void pixels anywhere
    assert not np.any(np.all(out == (0, 0, 0), axis=2))
    assert not np.any(np.all(out == (11, 16, 27), axis=2))


def test_tray_launcher_window_classification_and_focus_dedup(monkeypatch) -> None:
    import tray_launcher

    assert tray_launcher._classify_app_window("Chrome_WidgetWin_1", "Genshin Companion") == 2
    assert (
        tray_launcher._classify_app_window(
            "Chrome_WidgetWin_1",
            "Genshin Companion - Personal - Microsoft\u200b Edge",
        )
        == 1
    )
    assert (
        tray_launcher._classify_app_window(
            "Chrome_WidgetWin_1",
            "Genshin Companion - Google Chrome",
        )
        == 1
    )
    assert (
        tray_launcher._classify_app_window(
            "MozillaWindowClass",
            "Genshin Companion \u2014 Mozilla Firefox",
        )
        == 1
    )
    assert (
        tray_launcher._classify_app_window(
            "Chrome_WidgetWin_1",
            "README.md - Genshin Companion - Visual Studio Code",
        )
        == 0
    )
    assert tray_launcher._classify_app_window("CabinetWClass", "Genshin Companion") == 0
    assert (
        tray_launcher._classify_app_window(
            "Chrome_WidgetWin_1",
            "HoYoLAB - Google Chrome",
        )
        == 0
    )

    monkeypatch.setenv("GENSHIN_COMPANION_NO_BROWSER", "1")
    focus_calls = 0
    popen_calls: list[list[str]] = []
    webbrowser_calls: list[str] = []

    def _fake_focus() -> bool:
        nonlocal focus_calls
        focus_calls += 1
        return True

    def _fake_popen(cmd: list[str], **_kwargs: object) -> object:
        popen_calls.append(cmd)
        return object()

    monkeypatch.setattr(tray_launcher, "focus_existing_app_window", _fake_focus)
    monkeypatch.setattr(subprocess, "Popen", _fake_popen)
    monkeypatch.setattr(webbrowser, "open", lambda url: webbrowser_calls.append(url) or True)

    tray_launcher.open_app_window()
    assert focus_calls == 0
    assert popen_calls == []
    assert webbrowser_calls == []

    monkeypatch.setenv("GENSHIN_COMPANION_NO_BROWSER", "")
    monkeypatch.delenv("GENSHIN_COMPANION_NO_BROWSER", raising=False)
    tray_launcher.open_app_window()
    assert focus_calls == 1
    assert popen_calls == []
    assert webbrowser_calls == []

    monkeypatch.setattr(tray_launcher, "focus_existing_app_window", lambda: False)
    monkeypatch.setattr(tray_launcher, "_find_chromium_browser", lambda: r"C:\Browser\msedge.exe")
    tray_launcher.open_app_window()
    assert popen_calls == [
        [
            r"C:\Browser\msedge.exe",
            f"--app={tray_launcher.APP_URL}",
            "--window-size=1600,900",
        ]
    ]
    assert webbrowser_calls == []


def test_tray_launcher_instance_mutex() -> None:
    import tray_launcher

    if sys.platform != "win32":
        return

    port = 54321
    handle, acquired = tray_launcher._acquire_instance_mutex(port)
    try:
        assert acquired is True
        assert handle is not None

        second_handle, second_acquired = tray_launcher._acquire_instance_mutex(port)
        assert second_handle is None
        assert second_acquired is False
    finally:
        tray_launcher._release_instance_mutex(handle)

    reacquired_handle, reacquired = tray_launcher._acquire_instance_mutex(port)
    try:
        assert reacquired is True
        assert reacquired_handle is not None
    finally:
        tray_launcher._release_instance_mutex(reacquired_handle)


def test_tray_launcher_overlapping_open_app_window_spawns_once(monkeypatch) -> None:
    import tray_launcher

    monkeypatch.setenv("GENSHIN_COMPANION_NO_BROWSER", "")
    monkeypatch.delenv("GENSHIN_COMPANION_NO_BROWSER", raising=False)
    monkeypatch.setattr(tray_launcher, "APP_PORT", 54322)
    monkeypatch.setattr(
        tray_launcher,
        "_find_chromium_browser",
        lambda: r"C:\Browser\msedge.exe",
    )

    window_ready = threading.Event()
    popen_calls: list[list[str]] = []
    focus_hits = 0
    state_lock = threading.Lock()
    spawn_timer: threading.Timer | None = None

    def _fake_find() -> int | None:
        return 12345 if window_ready.is_set() else None

    def _fake_focus() -> bool:
        nonlocal focus_hits
        if not window_ready.is_set():
            return False
        with state_lock:
            focus_hits += 1
        return True

    def _fake_popen(cmd: list[str], **_kwargs: object) -> object:
        nonlocal spawn_timer
        with state_lock:
            popen_calls.append(cmd)
        spawn_timer = threading.Timer(0.15, window_ready.set)
        spawn_timer.start()
        return object()

    monkeypatch.setattr(tray_launcher, "_find_existing_app_window", _fake_find)
    monkeypatch.setattr(tray_launcher, "focus_existing_app_window", _fake_focus)
    monkeypatch.setattr(subprocess, "Popen", _fake_popen)

    barrier = threading.Barrier(2)

    def _caller() -> None:
        barrier.wait(timeout=5.0)
        tray_launcher.open_app_window()

    try:
        with ThreadPoolExecutor(max_workers=2) as pool:
            f1 = pool.submit(_caller)
            f2 = pool.submit(_caller)
            f1.result(timeout=10.0)
            f2.result(timeout=10.0)
    finally:
        if spawn_timer is not None:
            spawn_timer.cancel()

    assert len(popen_calls) == 1
    assert focus_hits >= 1


def test_tray_launcher_orderly_shutdown_event() -> None:
    import ctypes
    from ctypes import wintypes

    import tray_launcher

    if sys.platform != "win32":
        return

    triggered = threading.Event()
    cleanup = tray_launcher._start_shutdown_event_listener(triggered.set)
    try:
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.OpenEventW.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.LPCWSTR]
        kernel32.OpenEventW.restype = wintypes.HANDLE
        kernel32.SetEvent.argtypes = [wintypes.HANDLE]
        kernel32.SetEvent.restype = wintypes.BOOL
        kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
        kernel32.CloseHandle.restype = wintypes.BOOL

        event_modify_state = 0x0002
        ev = kernel32.OpenEventW(
            event_modify_state,
            False,
            tray_launcher._shutdown_event_name(),
        )
        assert ev
        try:
            assert kernel32.SetEvent(ev)
        finally:
            kernel32.CloseHandle(ev)

        assert triggered.wait(timeout=2.0) is True
    finally:
        cleanup()


def test_installer_shutdown_script_parses_and_scopes_to_target_path(
    tmp_path: Path,
) -> None:
    if sys.platform != "win32":
        return

    ps_exe = Path(os.environ.get("SYSTEMROOT", r"C:\Windows")) / (
        r"System32\WindowsPowerShell\v1.0\powershell.exe"
    )
    ping_exe = Path(os.environ.get("SYSTEMROOT", r"C:\Windows")) / r"System32\ping.exe"
    if not ps_exe.is_file() or not ping_exe.is_file():
        pytest.skip("Windows PowerShell or ping.exe unavailable")

    iss_file = app_paths.get_bundle_root() / "packaging" / "installer.iss"
    iss_text = iss_file.read_text(encoding="utf-8")
    match = re.search(
        r"PsScript\s*:=\s*(.*?);\s*Params\s*:=",
        iss_text,
        flags=re.DOTALL,
    )
    assert match is not None

    parts = re.findall(r"'((?:[^']|'')*)'", match.group(1))
    # Reassemble with explicit EscapedTarget marker around the concatenation gap
    raw_template = ""
    for line in match.group(1).splitlines():
        if "EscapedTarget" in line:
            segs = re.findall(r"'((?:[^']|'')*)'", line)
            assert len(segs) == 2
            raw_template += (
                segs[0].replace("''", "'")
                + "__TARGET_EXE__"
                + segs[1].replace("''", "'")
            )
        else:
            for seg in re.findall(r"'((?:[^']|'')*)'", line):
                raw_template += seg.replace("''", "'")
    assert len(parts) > 5

    installed_dir = tmp_path / "O'Brien Installed"
    portable_dir = tmp_path / "Portable Copy"
    installed_dir.mkdir()
    portable_dir.mkdir()
    proc_name = "gc_test_dummy.exe"
    installed_exe = installed_dir / proc_name
    portable_exe = portable_dir / proc_name
    shutil.copy2(ping_exe, installed_exe)
    shutil.copy2(ping_exe, portable_exe)

    decoded_script = raw_template.replace(
        "{#AppExeName}",
        proc_name,
    ).replace(
        "__TARGET_EXE__",
        str(installed_exe).replace("'", "''"),
    )

    creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    parse_check = subprocess.run(
        [
            str(ps_exe),
            "-NoProfile",
            "-NonInteractive",
            "-Command",
            (
                "$errs=$null; [void][System.Management.Automation.Language.Parser]"
                "::ParseInput([Console]::In.ReadToEnd(), [ref]$null, [ref]$errs); "
                "if ($errs.Count -gt 0) { $errs | ForEach-Object { Write-Error $_.Message }; "
                "exit 1 }"
            ),
        ],
        input=decoded_script,
        text=True,
        capture_output=True,
        creationflags=creationflags,
        timeout=15,
    )
    assert parse_check.returncode == 0, parse_check.stderr

    installed_proc = subprocess.Popen(
        [str(installed_exe), "127.0.0.1", "-n", "30"],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        creationflags=creationflags,
    )
    portable_proc = subprocess.Popen(
        [str(portable_exe), "127.0.0.1", "-n", "30"],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        creationflags=creationflags,
    )
    try:
        run_res = subprocess.run(
            [
                str(ps_exe),
                "-NoProfile",
                "-NonInteractive",
                "-WindowStyle",
                "Hidden",
                "-ExecutionPolicy",
                "Bypass",
                "-Command",
                decoded_script,
            ],
            capture_output=True,
            text=True,
            creationflags=creationflags,
            timeout=20,
        )
        assert run_res.returncode == 0, run_res.stderr
        assert installed_proc.poll() is not None
        assert portable_proc.poll() is None

        # Even when no installed process is running, an external read lock must fail explicitly
        ps_cmd = [
            str(ps_exe),
            "-NoProfile",
            "-NonInteractive",
            "-WindowStyle",
            "Hidden",
            "-ExecutionPolicy",
            "Bypass",
            "-Command",
            decoded_script,
        ]
        with open(installed_exe, "rb"):
            locked_res = subprocess.run(
                ps_cmd,
                capture_output=True,
                text=True,
                creationflags=creationflags,
                timeout=20,
            )
            assert locked_res.returncode != 0
            assert portable_proc.poll() is None

        # Once the external handle closes, retrying succeeds cleanly
        retry_res = subprocess.run(
            ps_cmd,
            capture_output=True,
            text=True,
            creationflags=creationflags,
            timeout=20,
        )
        assert retry_res.returncode == 0, retry_res.stderr
        assert portable_proc.poll() is None
    finally:
        for proc in (installed_proc, portable_proc):
            if proc.poll() is None:
                proc.terminate()
                try:
                    proc.wait(timeout=3)
                except subprocess.TimeoutExpired:
                    proc.kill()
