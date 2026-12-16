"""Fetch & calibrate Genshin sub-maps (Enkanomiya, Chasm, Sea of Bygone Eras, Sacred Mountain).

100% passive and read-only: queries only HoYoLAB's public static map API
(zero cookies, zero login, zero game access) and saves local caches under:
    backend/data/user/map/submaps/<map_key>/
"""

from __future__ import annotations

import argparse
import concurrent.futures
import io
import json
import sys
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

from PIL import Image

BACKEND_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_SUBMAPS_DIR = BACKEND_ROOT / "data" / "user" / "map" / "submaps"
MAP_VOID_RGB = (16, 23, 31)  # Matches Leaflet .leaflet-container #10171f

SUBMAP_TARGETS: dict[str, tuple[int, str, float]] = {
    "enkanomiya": (7, "Enkanomiya", 480.0),
    "chasm_underground": (9, "The Chasm: Underground Mines", 480.0),
    "sea_of_bygone_eras": (34, "Sea of Bygone Eras", 480.0),
    "ancient_sacred_mountain": (36, "Ancient Sacred Mountain", 480.0),
}

SUBMAP_LAYER_LABEL_MAP: dict[int, tuple[str, str]] = {
    # Waypoints & Statues
    2: ("waypoints", "Statue of The Seven"),
    3: ("waypoints", "Teleport Waypoint"),
    # Domains
    154: ("domains", "Domain"),
    # Oculi
    5: ("oculi", "Anemoculus"),
    6: ("oculi", "Geoculus"),
    194: ("oculi", "Electroculus"),
    403: ("oculi", "Dendroculus"),
    508: ("oculi", "Hydroculus"),
    626: ("oculi", "Pyroculus"),
    694: ("oculi", "Lunoculus"),
    833: ("oculi", "Cryoculus"),
    # Shrines of Depths
    8: ("shrines", "Mondstadt Shrine of Depths"),
    9: ("shrines", "Liyue Shrine of Depths"),
    212: ("shrines", "Inazuma Shrine of Depths"),
    411: ("shrines", "Sumeru Shrine of Depths"),
    509: ("shrines", "Fontaine Shrine of Depths"),
    577: ("shrines", "Natlan Shrine of Depths"),
    703: ("shrines", "Borderland Shrine of Depths"),
    835: ("shrines", "Snezhnaya Shrine of Depths"),
    # Chests
    17: ("chests", "Common Chest"),
    44: ("chests", "Exquisite Chest"),
    45: ("chests", "Precious Chest"),
    46: ("chests", "Luxurious Chest"),
    269: ("chests", "Remarkable Chest"),
    # Region collectibles
    320: ("collectibles", "Key Sigil I"),
    325: ("collectibles", "Key Sigil II"),
    326: ("collectibles", "Key Sigil III"),
    327: ("collectibles", "Key Sigil IV"),
    328: ("collectibles", "Key Sigil V"),
    357: ("collectibles", "Lumenspar"),
}

SUBMAP_LAYER_DISPLAY_NAMES: tuple[tuple[str, str], ...] = (
    ("waypoints", "Waypoints & Statues"),
    ("domains", "Domains"),
    ("oculi", "Oculi"),
    ("shrines", "Shrines of Depths"),
    ("chests", "Chests"),
    ("collectibles", "Collectibles"),
)


def _fetch_bytes(url: str, timeout: int = 25) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read()


def _fetch_json(url: str, timeout: int = 25) -> dict[str, Any]:
    return json.loads(_fetch_bytes(url, timeout=timeout).decode("utf-8"))


def hoyolab_point_to_world(
    x_pos: float,
    y_pos: float,
    meta: dict[str, Any],
) -> tuple[float, float] | None:
    ox, oy = meta["origin_native"]
    crop_x0 = float(meta["crop_x0_native"])
    crop_y0 = float(meta["crop_y0_native"])
    side = float(meta["side_native"])

    nx = (float(ox) + x_pos - crop_x0) / side
    ny = (float(oy) + y_pos - crop_y0) / side
    wx = round(-4096.0 + nx * 8192.0, 1)
    wy = round(4096.0 - ny * 8192.0, 1)
    if not (-4096.0 <= wx <= 4096.0 and -4096.0 <= wy <= 4096.0):
        return None
    return wx, wy


def build_submap_meta(
    map_key: str,
    map_id: int,
    name: str,
    info_payload: dict[str, Any],
    *,
    minimap_world_span: float = 480.0,
) -> dict[str, Any]:
    d2 = info_payload["data"]["info"]["detail_v2"]
    total_w, total_h = d2["total_size"]
    ox, oy = d2["origin"]
    map_ver = str(d2["map_version"])
    side_native = float(max(int(total_w), int(total_h)))
    return {
        "map_key": map_key,
        "map_id": int(map_id),
        "name": name,
        "map_version": map_ver,
        "res_tier": "P0",
        "origin_native": [float(ox), float(oy)],
        "crop_x0_native": 0.0,
        "crop_y0_native": 0.0,
        "side_native": side_native,
        "canvas_size": int(side_native),
        "minimap_world_span": float(minimap_world_span),
    }


def stitch_submap_image(
    tiles_by_cr: dict[tuple[int, int], Image.Image],
    *,
    canvas_size: int = 4096,
) -> Image.Image:
    canvas = Image.new("RGB", (canvas_size, canvas_size), MAP_VOID_RGB)
    for (col, row), tile in tiles_by_cr.items():
        rgba_tile = tile.convert("RGBA") if tile.mode != "RGBA" else tile
        canvas.paste(rgba_tile, (col * 256, row * 256), rgba_tile)
    return canvas


def build_submap_layers_dataset(
    map_key: str,
    points: list[dict[str, Any]],
    meta: dict[str, Any],
) -> dict[str, Any]:
    grouped: dict[str, list[dict[str, Any]]] = {k: [] for k, _ in SUBMAP_LAYER_DISPLAY_NAMES}
    seen_ids: set[str] = set()

    for pt in points:
        try:
            label_id = int(pt.get("label_id", -1))
        except (TypeError, ValueError):
            continue
        mapping = SUBMAP_LAYER_LABEL_MAP.get(label_id)
        if mapping is None:
            continue

        layer_key, subtype = mapping
        norm_subtype = subtype.replace("\xa0", " ").strip()
        try:
            x_pos = float(pt["x_pos"])
            y_pos = float(pt["y_pos"])
            pt_id = int(pt["id"])
        except (KeyError, TypeError, ValueError):
            continue

        coords = hoyolab_point_to_world(x_pos, y_pos, meta)
        if coords is None:
            continue

        node_id = f"{map_key}_{layer_key}_{pt_id}"
        if node_id in seen_ids:
            continue
        seen_ids.add(node_id)

        wx, wy = coords
        grouped[layer_key].append(
            {
                "node_id": node_id,
                "subtype": norm_subtype,
                "x": wx,
                "y": wy,
            }
        )

    layers_out: dict[str, Any] = {}
    for layer_key, display_name in SUBMAP_LAYER_DISPLAY_NAMES:
        nodes = sorted(grouped[layer_key], key=lambda item: item["node_id"])
        layers_out[layer_key] = {
            "layer_key": layer_key,
            "label": display_name,
            "nodes": nodes,
        }

    return {
        "source": "hoyolab_detail_v2_public",
        "map_key": map_key,
        "layers": layers_out,
    }


def fetch_and_save_submap(
    map_key: str,
    *,
    output_dir: Path = DEFAULT_SUBMAPS_DIR,
    skip_images: bool = False,
    workers: int = 16,
) -> dict[str, Any]:
    if map_key not in SUBMAP_TARGETS:
        raise ValueError(f"Unknown sub-map '{map_key}'.")

    map_id, name, world_span = SUBMAP_TARGETS[map_key]
    info_url = (
        "https://sg-public-api-static.hoyolab.com/common/map_user/ys_obc/v1/map/info"
        f"?map_id={map_id}&app_sn=ys_obc&lang=en-us"
    )
    point_url = (
        "https://sg-public-api-static.hoyolab.com/common/map_user/ys_obc/v1/map/point/list"
        f"?map_id={map_id}&app_sn=ys_obc&lang=en-us"
    )

    info_payload = _fetch_json(info_url)
    meta = build_submap_meta(
        map_key,
        map_id,
        name,
        info_payload,
        minimap_world_span=world_span,
    )

    submap_dir = output_dir / map_key
    submap_dir.mkdir(parents=True, exist_ok=True)
    meta_path = submap_dir / "meta.json"
    map_path = submap_dir / "map.png"
    layers_path = submap_dir / "exploration_layers.json"

    meta_tmp = submap_dir / "meta.json.tmp"
    map_tmp = submap_dir / "map.png.tmp"
    layers_tmp = submap_dir / "exploration_layers.json.tmp"

    try:
        if not skip_images:
            canvas_size = int(meta["canvas_size"])
            grid_n = max(1, canvas_size // 256)
            coords = [(c, r) for r in range(grid_n) for c in range(grid_n)]
            map_ver = meta["map_version"]

            def _download(
                cr: tuple[int, int],
            ) -> tuple[int, int, str, Image.Image | None]:
                c, r = cr
                url = (
                    f"https://act-webstatic.hoyoverse.com/map_manage/map/"
                    f"{map_id}/{map_ver}/{c}_{r}_P0.webp"
                )
                try:
                    raw = _fetch_bytes(url, timeout=20)
                    if len(raw) < 120:
                        return c, r, "empty", None
                    with Image.open(io.BytesIO(raw)) as tile:
                        return c, r, "ok", tile.convert("RGBA")
                except urllib.error.HTTPError as exc:
                    if exc.code == 404:
                        return c, r, "empty", None
                    return c, r, "error", None
                except Exception:
                    return c, r, "error", None

            tiles_by_cr: dict[tuple[int, int], Image.Image] = {}
            failed_tiles = 0
            with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as pool:
                for c, r, tile_status, tile in pool.map(_download, coords):
                    if tile_status == "ok" and tile is not None:
                        tiles_by_cr[(c, r)] = tile
                    elif tile_status == "error":
                        failed_tiles += 1

            if failed_tiles > 0 or not tiles_by_cr:
                raise RuntimeError(
                    f"[{map_key}] Sub-map tile download failed "
                    f"({len(tiles_by_cr)}/{len(coords)} ok, {failed_tiles} errors); "
                    "retaining existing cached map."
                )

            stitched = stitch_submap_image(tiles_by_cr, canvas_size=canvas_size)
            stitched.save(map_tmp, format="PNG", optimize=True)

        point_payload = _fetch_json(point_url)
        points = point_payload.get("data", {}).get("point_list", [])
        if not isinstance(points, list):
            raise ValueError(f"Unexpected point_list format for {map_key}.")

        layers_dataset = build_submap_layers_dataset(map_key, points, meta)
        meta_tmp.write_text(json.dumps(meta, indent=2), encoding="utf-8")
        layers_tmp.write_text(
            json.dumps(layers_dataset, separators=(",", ":"), ensure_ascii=False),
            encoding="utf-8",
        )

        # Atomically promote staged files only after all fetches succeed
        if not skip_images and map_tmp.exists():
            map_tmp.replace(map_path)
            print(
                f"[{map_key}] Saved {map_path} "
                f"({len(tiles_by_cr)}/{len(coords)} tiles)"
            )
        meta_tmp.replace(meta_path)
        layers_tmp.replace(layers_path)
    finally:
        for tmp_file in (meta_tmp, map_tmp, layers_tmp):
            tmp_file.unlink(missing_ok=True)

    counts = {k: len(v["nodes"]) for k, v in layers_dataset["layers"].items()}
    print(f"[{map_key}] Saved layers to {layers_path}: {counts}")
    return {"meta": meta, "layer_counts": counts}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Fetch public HoYoLAB sub-maps and exploration layers."
    )
    parser.add_argument(
        "--map",
        choices=("all", *SUBMAP_TARGETS.keys()),
        default="all",
    )
    parser.add_argument("--skip-images", action="store_true")
    parser.add_argument("--workers", type=int, default=16)
    parser.add_argument("--output-dir", type=Path, default=DEFAULT_SUBMAPS_DIR)
    args = parser.parse_args(argv)

    targets = list(SUBMAP_TARGETS.keys()) if args.map == "all" else [args.map]
    for key in targets:
        fetch_and_save_submap(
            key,
            output_dir=args.output_dir,
            skip_images=args.skip_images,
            workers=max(1, args.workers),
        )
    return 0


if __name__ == "__main__":
    sys.exit(main())
