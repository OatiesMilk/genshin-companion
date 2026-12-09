"""Sub-map registry, configuration, reference images, and Leaflet tile slicing."""

from __future__ import annotations

import io
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from PIL import Image

from app.config import Settings
from app.schemas.map import (
    WORLD_MAX,
    WORLD_MIN,
    MapConfigResponse,
    SubMapInfo,
    SubMapKey,
)
from app.services import map_tiles as map_tiles_service
from app.services import underground_floors as underground_floors_service

BACKEND_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_SUBMAPS_DIR = BACKEND_ROOT / "data" / "user" / "map" / "submaps"
DEFAULT_TEYVAT_LAYERS_PATH = BACKEND_ROOT / "data" / "user" / "map" / "exploration_layers.json"

TILE_SIZE = map_tiles_service.TILE_SIZE
MIN_SUBMAP_ZOOM = 0
MAX_SUBMAP_ZOOM = 6


class UnknownSubMapError(KeyError):
    """Raised when a requested sub-map key is invalid."""


@dataclass(frozen=True)
class SubMapSpec:
    map_key: SubMapKey
    map_id: int
    name: str
    short_label: str
    minimap_world_span: float
    default_max_native_zoom: int


SUBMAP_ORDER: tuple[SubMapSpec, ...] = (
    SubMapSpec(
        map_key="teyvat",
        map_id=2,
        name="Teyvat",
        short_label="Teyvat",
        minimap_world_span=112.0,
        default_max_native_zoom=6,
    ),
    SubMapSpec(
        map_key="enkanomiya",
        map_id=7,
        name="Enkanomiya",
        short_label="Enkanomiya",
        minimap_world_span=480.0,
        default_max_native_zoom=3,
    ),
    SubMapSpec(
        map_key="chasm_underground",
        map_id=9,
        name="The Chasm: Underground Mines",
        short_label="Chasm Mines",
        minimap_world_span=480.0,
        default_max_native_zoom=3,
    ),
    SubMapSpec(
        map_key="sea_of_bygone_eras",
        map_id=34,
        name="Sea of Bygone Eras",
        short_label="Bygone Eras",
        minimap_world_span=480.0,
        default_max_native_zoom=3,
    ),
    SubMapSpec(
        map_key="ancient_sacred_mountain",
        map_id=36,
        name="Ancient Sacred Mountain",
        short_label="Sacred Mtn",
        minimap_world_span=480.0,
        default_max_native_zoom=3,
    ),
)

SUBMAP_REGISTRY: dict[SubMapKey, SubMapSpec] = {spec.map_key: spec for spec in SUBMAP_ORDER}


def validate_submap_key(map_key: str) -> SubMapKey:
    norm = map_key.strip().lower()
    if norm not in SUBMAP_REGISTRY:
        raise UnknownSubMapError(f"Unknown sub-map '{map_key}'.")
    return norm  # type: ignore[return-value]


def get_submap_dir(
    map_key: SubMapKey,
    *,
    submaps_dir: Path | None = None,
) -> Path:
    base_dir = submaps_dir if submaps_dir is not None else DEFAULT_SUBMAPS_DIR
    return base_dir / map_key


def resolve_submap_reference_path(
    map_key: SubMapKey,
    *,
    submaps_dir: Path | None = None,
) -> Path:
    return get_submap_dir(map_key, submaps_dir=submaps_dir) / "map.png"


def resolve_submap_meta_path(
    map_key: SubMapKey,
    *,
    submaps_dir: Path | None = None,
) -> Path:
    return get_submap_dir(map_key, submaps_dir=submaps_dir) / "meta.json"


def resolve_submap_layers_path(
    map_key: SubMapKey,
    *,
    submaps_dir: Path | None = None,
) -> Path:
    return get_submap_dir(map_key, submaps_dir=submaps_dir) / "exploration_layers.json"


def load_submap_meta(
    map_key: SubMapKey,
    *,
    submaps_dir: Path | None = None,
) -> dict[str, Any] | None:
    meta_path = resolve_submap_meta_path(map_key, submaps_dir=submaps_dir)
    if not meta_path.is_file():
        return None
    try:
        data = json.loads(meta_path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else None
    except Exception:
        return None


def _resolve_teyvat_reference_path(settings: Settings) -> Path | None:
    """Strictly mirror ReferenceMap.resolve_reference_path(settings) without silent fallback."""
    ref_path = settings.MAP_REFERENCE_PATH.strip()
    if not ref_path:
        return None
    candidate = Path(ref_path)
    if not candidate.is_file():
        return None
    return candidate


def resolve_reference_image_for_map(
    settings: Settings,
    map_key: str,
    *,
    submaps_dir: Path | None = None,
) -> Path | None:
    canonical = validate_submap_key(map_key)
    if canonical == "teyvat":
        return _resolve_teyvat_reference_path(settings)
    candidate = resolve_submap_reference_path(canonical, submaps_dir=submaps_dir)
    return candidate if candidate.is_file() else None


def get_submap_config(
    settings: Settings,
    map_key: str = "teyvat",
    *,
    submaps_dir: Path | None = None,
    underground_dir: Path | None = None,
) -> MapConfigResponse:
    canonical = validate_submap_key(map_key)
    spec = SUBMAP_REGISTRY[canonical]

    if canonical == "teyvat":
        has_ref = _resolve_teyvat_reference_path(settings) is not None
        has_hd_tiles = has_ref and map_tiles_service.load_teyvat_meta() is not None
        floors_count = underground_floors_service.list_floors(
            "teyvat", underground_dir=underground_dir
        ).total_count
        return MapConfigResponse(
            map_key="teyvat",
            name=spec.name,
            has_reference_map=has_ref,
            reference_url="/api/map/reference" if has_ref else None,
            tiles_url="/api/map/tiles/{z}/{x}/{y}.png" if has_hd_tiles else None,
            max_zoom=7 if has_hd_tiles else 5,
            max_native_zoom=6 if has_hd_tiles else 5,
            world_min=WORLD_MIN,
            world_max=WORLD_MAX,
            map_scale=1.0 / 16.0,
            underground_floors_count=floors_count,
        )

    has_ref = resolve_submap_reference_path(canonical, submaps_dir=submaps_dir).is_file()
    has_meta = load_submap_meta(canonical, submaps_dir=submaps_dir) is not None
    has_hd_tiles = has_ref and has_meta
    return MapConfigResponse(
        map_key=canonical,
        name=spec.name,
        has_reference_map=has_ref,
        reference_url=f"/api/map/submaps/{canonical}/reference" if has_ref else None,
        tiles_url=f"/api/map/submaps/{canonical}/tiles/{{z}}/{{x}}/{{y}}.png"
        if has_hd_tiles
        else None,
        max_zoom=6 if has_hd_tiles else 5,
        max_native_zoom=3,
        world_min=WORLD_MIN,
        world_max=WORLD_MAX,
        map_scale=1.0 / 16.0,
        underground_floors_count=0,
    )


def list_submaps_info(
    settings: Settings,
    *,
    submaps_dir: Path | None = None,
    underground_dir: Path | None = None,
    teyvat_layers_path: Path | None = None,
) -> list[SubMapInfo]:
    resolved_teyvat_layers = (
        teyvat_layers_path if teyvat_layers_path is not None else DEFAULT_TEYVAT_LAYERS_PATH
    )
    result: list[SubMapInfo] = []
    for spec in SUBMAP_ORDER:
        cfg = get_submap_config(
            settings,
            spec.map_key,
            submaps_dir=submaps_dir,
            underground_dir=underground_dir,
        )
        if spec.map_key == "teyvat":
            has_layers = resolved_teyvat_layers.is_file()
        else:
            has_layers = resolve_submap_layers_path(
                spec.map_key, submaps_dir=submaps_dir
            ).is_file()

        result.append(
            SubMapInfo(
                map_key=spec.map_key,
                map_id=spec.map_id,
                name=spec.name,
                short_label=spec.short_label,
                has_reference_map=cfg.has_reference_map,
                has_hd_tiles=cfg.tiles_url is not None,
                has_layers=has_layers,
                has_underground_floors=cfg.underground_floors_count > 0,
                reference_url=cfg.reference_url,
                tiles_url=cfg.tiles_url,
                max_zoom=cfg.max_zoom,
                max_native_zoom=cfg.max_native_zoom,
                world_min=cfg.world_min,
                world_max=cfg.world_max,
                map_scale=cfg.map_scale,
            )
        )
    return result


def get_submap_tile(
    map_key: str,
    z: int,
    x: int,
    y: int,
    *,
    allow_network: bool = True,
    submaps_dir: Path | None = None,
) -> bytes:
    """Serve a 256x256 PNG tile for any SubMapKey aligned 1:1 with MAP_BOUNDS."""
    canonical = validate_submap_key(map_key)
    if z < MIN_SUBMAP_ZOOM or z > MAX_SUBMAP_ZOOM:
        return map_tiles_service._transparent_tile_png()

    if canonical == "teyvat":
        return map_tiles_service.get_hd_map_tile(z, x, y, allow_network=allow_network)

    scale = float(2**z)
    lng0 = x * TILE_SIZE / scale
    lng1 = (x + 1) * TILE_SIZE / scale
    lat1 = -y * TILE_SIZE / scale
    lat0 = -(y + 1) * TILE_SIZE / scale

    u0 = (lng0 + 256.0) / 512.0
    u1 = (lng1 + 256.0) / 512.0
    v0 = (256.0 - lat1) / 512.0
    v1 = (256.0 - lat0) / 512.0

    # Short-circuit out-of-bounds tiles before touching disk cache
    if u1 <= 0.0 or u0 >= 1.0 or v1 <= 0.0 or v0 >= 1.0:
        return map_tiles_service._transparent_tile_png()

    submap_dir = get_submap_dir(canonical, submaps_dir=submaps_dir)
    cached_path = submap_dir / "tiles" / str(z) / f"{x}_{y}.png"
    if cached_path.is_file():
        try:
            return cached_path.read_bytes()
        except Exception:
            cached_path.unlink(missing_ok=True)

    ref_path = resolve_submap_reference_path(canonical, submaps_dir=submaps_dir)
    if not ref_path.is_file():
        return map_tiles_service._transparent_tile_png()

    try:
        with Image.open(ref_path) as raw_img:
            rgba = raw_img.convert("RGBA")
            img_w, img_h = rgba.size
            if img_w <= 0 or img_h <= 0:
                return map_tiles_service._transparent_tile_png()

            px0 = u0 * img_w
            px1 = u1 * img_w
            py0 = v0 * img_h
            py1 = v1 * img_h

            ix0 = max(0.0, px0)
            iy0 = max(0.0, py0)
            ix1 = min(float(img_w), px1)
            iy1 = min(float(img_h), py1)
            if ix1 <= ix0 or iy1 <= iy0:
                return map_tiles_service._transparent_tile_png()

            cropped = rgba.crop((px0, py0, px1, py1))
            final_tile = cropped.resize((TILE_SIZE, TILE_SIZE), Image.Resampling.LANCZOS)
    except Exception:
        return map_tiles_service._transparent_tile_png()

    buf = io.BytesIO()
    final_tile.save(buf, format="PNG")
    png_bytes = buf.getvalue()

    cached_path.parent.mkdir(parents=True, exist_ok=True)
    cached_path.write_bytes(png_bytes)
    return png_bytes
