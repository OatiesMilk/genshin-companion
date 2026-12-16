"""Offline tests for centralized dev vs. frozen/packaged path resolution and seeding."""

from __future__ import annotations

import os
import sys
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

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

    # Creating portable.txt next to the executable switches user data & .env to <exe_dir>/data
    portable_marker = exe_dir / "portable.txt"
    portable_marker.write_text("portable\n", encoding="utf-8")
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
