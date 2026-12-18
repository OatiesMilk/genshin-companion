"""Local-cached native-resolution HoYoLAB detail_v2 tile service for Monitor 2 Leaflet map.

100% passive and read-only: fetches public static detail_v2 tiles (no cookies/login)
only on cache miss for zoom levels 4..6, caches them locally on disk, and aligns 1:1
with MAP_BOUNDS ([-256, +256]) via backend/data/user/map/teyvat_meta.json.
"""

from __future__ import annotations

import io
import json
import math
import re
from functools import lru_cache
from pathlib import Path
from typing import Any

from PIL import Image

from app.paths import MAP_ASSETS_IO_LOCK, get_map_user_dir
from app.services.underground_floors import fetch_allowed_cdn_bytes

_SAFE_MAP_VERSION_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")


def is_safe_map_version(value: Any) -> bool:
    """Return True if map_version is a safe path/URL segment without traversal."""
    return isinstance(value, str) and bool(_SAFE_MAP_VERSION_RE.match(value))

_MAP_USER_DIR = get_map_user_dir()
DEFAULT_META_PATH = _MAP_USER_DIR / "teyvat_meta.json"
DEFAULT_TILES_DIR = _MAP_USER_DIR / "tiles"
DEFAULT_RAW_DIR = _MAP_USER_DIR / "tiles_raw"

TILE_SIZE = 256
MIN_HD_ZOOM = 0
MAX_HD_ZOOM = 6


@lru_cache(maxsize=1)
def _transparent_tile_png() -> bytes:
    buf = io.BytesIO()
    Image.new("RGBA", (TILE_SIZE, TILE_SIZE), (0, 0, 0, 0)).save(buf, format="PNG")
    return buf.getvalue()


def load_teyvat_meta(meta_path: Path = DEFAULT_META_PATH) -> dict[str, Any] | None:
    with MAP_ASSETS_IO_LOCK:
        if not meta_path.exists():
            return None
        try:
            data = json.loads(meta_path.read_text(encoding="utf-8"))
            if not isinstance(data, dict) or not is_safe_map_version(data.get("map_version")):
                return None
            return data
        except Exception:
            return None


def _fetch_hoyolab_raw_tile(
    map_version: str,
    col: int,
    row: int,
    tier: str,
    *,
    raw_dir: Path,
    allow_network: bool,
) -> Image.Image | None:
    """Load a raw 256x256 HoYoLAB detail_v2 tile from disk cache (or public CDN on miss)."""
    if not is_safe_map_version(map_version):
        return None
    tier_dir = raw_dir / map_version / tier
    tile_path = tier_dir / f"{col}_{row}.webp"
    empty_marker = tier_dir / f"{col}_{row}.empty"

    if empty_marker.exists():
        return None

    if tile_path.exists():
        try:
            return Image.open(tile_path).convert("RGBA")
        except Exception:
            tile_path.unlink(missing_ok=True)

    if not allow_network:
        return None

    url = f"https://act-webstatic.hoyoverse.com/map_manage/map/2/{map_version}/{col}_{row}_{tier}.webp"
    try:
        raw = fetch_allowed_cdn_bytes(url, timeout=12.0, max_bytes=10 * 1024 * 1024)
        tier_dir.mkdir(parents=True, exist_ok=True)
        if len(raw) < 120:
            empty_marker.write_bytes(b"")
            return None
        img = Image.open(io.BytesIO(raw)).convert("RGBA")
        tile_path.write_bytes(raw)
        return img
    except Exception:
        return None


def get_hd_map_tile(
    z: int,
    x: int,
    y: int,
    *,
    allow_network: bool = True,
    meta_path: Path = DEFAULT_META_PATH,
    tiles_dir: Path = DEFAULT_TILES_DIR,
    raw_dir: Path = DEFAULT_RAW_DIR,
) -> bytes:
    """Return a 256x256 PNG tile for Leaflet L.CRS.Simple aligned 1:1 with MAP_BOUNDS."""
    if z < MIN_HD_ZOOM or z > MAX_HD_ZOOM:
        return _transparent_tile_png()

    meta = load_teyvat_meta(meta_path)
    if meta is None:
        return _transparent_tile_png()

    map_version = str(meta["map_version"])
    scale = float(2**z)
    lng0 = x * TILE_SIZE / scale
    lng1 = (x + 1) * TILE_SIZE / scale
    lat1 = -y * TILE_SIZE / scale
    lat0 = -(y + 1) * TILE_SIZE / scale

    u0 = (lng0 + 256.0) / 512.0
    u1 = (lng1 + 256.0) / 512.0
    v0 = (256.0 - lat1) / 512.0
    v1 = (256.0 - lat0) / 512.0

    if u1 <= 0.0 or u0 >= 1.0 or v1 <= 0.0 or v0 >= 1.0:
        return _transparent_tile_png()

    cached_path = tiles_dir / map_version / str(z) / f"{x}_{y}.png"
    if cached_path.exists():
        try:
            return cached_path.read_bytes()
        except Exception:
            cached_path.unlink(missing_ok=True)

    # Pick native detail_v2 tier: N1 (0.5x) for z <= 4, P0 (1.0x full 36K) for z >= 5
    if z <= 4:
        tier = "N1"
        tier_scale = 0.5
    else:
        tier = "P0"
        tier_scale = 1.0

    crop_x0_nat = float(meta["crop_x0_native"])
    crop_y0_nat = float(meta["crop_y0_native"])
    side_nat = float(meta["side_native"])

    tx0 = (crop_x0_nat + u0 * side_nat) * tier_scale
    tx1 = (crop_x0_nat + u1 * side_nat) * tier_scale
    ty0 = (crop_y0_nat + v0 * side_nat) * tier_scale
    ty1 = (crop_y0_nat + v1 * side_nat) * tier_scale

    col_start = int(math.floor(tx0 / TILE_SIZE))
    col_end = int(math.ceil(tx1 / TILE_SIZE))
    row_start = int(math.floor(ty0 / TILE_SIZE))
    row_end = int(math.ceil(ty1 / TILE_SIZE))

    # Bound tile fan-out safely (at z=4..6, a tile spans at most 3x3 HoYoLAB tiles)
    if (col_end - col_start) > 4 or (row_end - row_start) > 4:
        return _transparent_tile_png()

    mosaic_w = max(1, (col_end - col_start) * TILE_SIZE)
    mosaic_h = max(1, (row_end - row_start) * TILE_SIZE)
    mosaic = Image.new("RGBA", (mosaic_w, mosaic_h), (0, 0, 0, 0))
    any_tile = False

    for row in range(row_start, row_end):
        for col in range(col_start, col_end):
            if col < 0 or row < 0:
                continue
            raw_img = _fetch_hoyolab_raw_tile(
                map_version,
                col,
                row,
                tier,
                raw_dir=raw_dir,
                allow_network=allow_network,
            )
            if raw_img is not None:
                dest_x = (col - col_start) * TILE_SIZE
                dest_y = (row - row_start) * TILE_SIZE
                mosaic.paste(raw_img, (dest_x, dest_y))
                any_tile = True

    if not any_tile:
        return _transparent_tile_png()

    crop_left = tx0 - col_start * TILE_SIZE
    crop_top = ty0 - row_start * TILE_SIZE
    crop_right = tx1 - col_start * TILE_SIZE
    crop_bottom = ty1 - row_start * TILE_SIZE

    cropped = mosaic.crop((crop_left, crop_top, crop_right, crop_bottom))
    final_tile = cropped.resize((TILE_SIZE, TILE_SIZE), Image.Resampling.LANCZOS)

    buf = io.BytesIO()
    final_tile.save(buf, format="PNG")
    png_bytes = buf.getvalue()

    cached_path.parent.mkdir(parents=True, exist_ok=True)
    cached_path.write_bytes(png_bytes)
    return png_bytes
