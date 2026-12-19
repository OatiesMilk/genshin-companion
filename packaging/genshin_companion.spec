# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller onedir spec for Genshin Companion (Windows desktop tray app)."""

from __future__ import annotations

from pathlib import Path

from PyInstaller.utils.hooks import collect_all, collect_data_files, collect_submodules

REPO_ROOT = Path(SPECPATH).resolve().parent
BACKEND_DIR = REPO_ROOT / "backend"
DIST_DIR = REPO_ROOT / "frontend" / "dist"
PUBLIC_DIR = REPO_ROOT / "frontend" / "public"
MAP_SOURCE_DIR = BACKEND_DIR / "data" / "user" / "map"

rapid_datas, rapid_bins, rapid_hidden = collect_all("rapidocr_onnxruntime")
genshin_datas = collect_data_files("genshin")

datas: list[tuple[str, str]] = [
    (str(BACKEND_DIR / "app" / "data"), "app/data"),
    (str(DIST_DIR), "frontend/dist"),
]
for name in (
    "CompanionSignIn.exe", "WebView2Loader.dll", "LICENSE.txt",
    "Microsoft.Web.WebView2.Core.dll", "Microsoft.Web.WebView2.WinForms.dll",
):
    datas.append((str(REPO_ROOT / "build" / "signin" / name), "signin"))

icon_ico = PUBLIC_DIR / "favicon.ico"
if icon_ico.is_file():
    datas.append((str(icon_ico), "."))

# Strictly allowlist static map assets (never bundle companion.db, .env, logs, or tile caches)
if MAP_SOURCE_DIR.is_dir():
    for fname in ("teyvat.png", "teyvat_meta.json", "exploration_layers.json"):
        candidate = MAP_SOURCE_DIR / fname
        if candidate.is_file():
            datas.append((str(candidate), "map_assets"))

    submaps_root = MAP_SOURCE_DIR / "submaps"
    if submaps_root.is_dir():
        for submap_dir in sorted(submaps_root.iterdir()):
            if not submap_dir.is_dir():
                continue
            for fname in ("map.png", "meta.json", "exploration_layers.json"):
                candidate = submap_dir / fname
                if candidate.is_file():
                    datas.append((str(candidate), f"map_assets/submaps/{submap_dir.name}"))

    floors_json = MAP_SOURCE_DIR / "underground" / "floors.json"
    if floors_json.is_file():
        datas.append((str(floors_json), "map_assets/underground"))

datas.extend(rapid_datas)
datas.extend(genshin_datas)

hiddenimports: list[str] = list(rapid_hidden)
for pkg in (
    "uvicorn.logging",
    "uvicorn.loops",
    "uvicorn.protocols",
    "uvicorn.lifespan",
):
    hiddenimports.extend(collect_submodules(pkg))

hiddenimports.extend(
    [
        "pystray._win32",
        "rookiepy",
        "aiosqlite",
        "sqlite3",
        "app.main",
        "app.paths",
        "app.config",
    ]
)

a = Analysis(
    [str(BACKEND_DIR / "tray_launcher.py")],
    pathex=[str(BACKEND_DIR)],
    binaries=rapid_bins,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[
        "pytest",
        "pytest_asyncio",
        "ruff",
        "tkinter",
        "_tkinter",
        "matplotlib",
        "scipy",
    ],
    noarchive=False,
    optimize=0,
)

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="GenshinCompanion",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=str(icon_ico) if icon_ico.is_file() else None,
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name="GenshinCompanion",
)
