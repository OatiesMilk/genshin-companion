from __future__ import annotations

import argparse
import concurrent.futures
import io
import json
import math
import urllib.request
from pathlib import Path

from PIL import Image

INFO_URL = (
    "https://sg-public-api-static.hoyolab.com/common/map_user/ys_obc/v1/map/info"
    "?map_id=2&app_sn=ys_obc&lang=en-us"
)
DEFAULT_OUT = Path(__file__).resolve().parent.parent / "data" / "user" / "map" / "teyvat.png"
DEFAULT_META = Path(__file__).resolve().parent.parent / "data" / "user" / "map" / "teyvat_meta.json"
MAP_VOID_RGB = (16, 23, 31)  # Matches Leaflet .leaflet-container #10171f


def _fetch_bytes(url: str) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=25) as resp:
        return resp.read()


def build_teyvat_map(
    *,
    out_path: Path = DEFAULT_OUT,
    meta_path: Path = DEFAULT_META,
    res_tier: str = "N2",
    target_canvas: int = 6144,
    workers: int = 16,
) -> dict:
    """Download public HoYoLAB detail_v2 Teyvat tiles and stitch a square PNG."""
    tier_scale = {"N3": 1.0 / 8.0, "N2": 1.0 / 4.0}[res_tier]
    tile_native = int(round(256.0 / tier_scale))

    meta = json.loads(_fetch_bytes(INFO_URL).decode("utf-8"))
    d2 = meta["data"]["info"]["detail_v2"]
    total_w, total_h = d2["total_size"]
    pad_x_nat, pad_y_nat = d2["padding"]
    orig_w, orig_h = d2["original_map_size"]
    ox, oy = d2["origin"]
    map_ver = d2["map_version"]

    # Keep the exact same playable-continent square crop so calibrated pins stay 1:1
    margin = 1024
    side_native = max(orig_w, orig_h) + 2 * margin
    cx_native = pad_x_nat + orig_w / 2.0
    cy_native = pad_y_nat + orig_h / 2.0
    crop_x0_nat = cx_native - side_native / 2.0
    crop_y0_nat = cy_native - side_native / 2.0
    crop_x1_nat = crop_x0_nat + side_native
    crop_y1_nat = crop_y0_nat + side_native

    max_cols = total_w // tile_native
    max_rows = total_h // tile_native
    col_start = max(0, int(math.floor(crop_x0_nat / tile_native)))
    col_end = min(max_cols, int(math.ceil(crop_x1_nat / tile_native)))
    row_start = max(0, int(math.floor(crop_y0_nat / tile_native)))
    row_end = min(max_rows, int(math.ceil(crop_y1_nat / tile_native)))

    coords = [(c, r) for r in range(row_start, row_end) for c in range(col_start, col_end)]
    print(
        f"detail_v2 {total_w}x{total_h}, tier={res_tier} "
        f"downloading {len(coords)} playable tiles ({col_end - col_start}x{row_end - row_start})..."
    )

    side_tier = int(round(side_native * tier_scale))
    crop_x0_tier = int(round(crop_x0_nat * tier_scale))
    crop_y0_tier = int(round(crop_y0_nat * tier_scale))
    square = Image.new("RGB", (side_tier, side_tier), MAP_VOID_RGB)

    def _download(cr: tuple[int, int]) -> tuple[int, int, Image.Image | None]:
        c, r = cr
        url = f"https://act-webstatic.hoyoverse.com/map_manage/map/2/{map_ver}/{c}_{r}_{res_tier}.webp"
        try:
            raw = _fetch_bytes(url)
            if len(raw) < 120:
                return c, r, None
            return c, r, Image.open(io.BytesIO(raw)).convert("RGBA")
        except Exception:
            return c, r, None

    done = 0
    non_empty = 0
    with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as pool:
        for c, r, tile in pool.map(_download, coords):
            if tile is not None:
                dest_x = c * 256 - crop_x0_tier
                dest_y = r * 256 - crop_y0_tier
                square.paste(tile, (dest_x, dest_y), tile)
                non_empty += 1
            done += 1
            if done % 100 == 0 or done == len(coords):
                print(f"Downloaded {done}/{len(coords)} tiles ({non_empty} non-empty)...")

    if side_tier != target_canvas:
        final_img = square.resize((target_canvas, target_canvas), Image.Resampling.LANCZOS)
    else:
        final_img = square

    out_path.parent.mkdir(parents=True, exist_ok=True)
    final_img.save(out_path, format="PNG", optimize=True)

    meta_out = {
        "map_version": map_ver,
        "res_tier": res_tier,
        "origin_native": [ox, oy],
        "crop_x0_native": crop_x0_nat,
        "crop_y0_native": crop_y0_nat,
        "side_native": side_native,
        "canvas_size": target_canvas,
    }
    meta_path.write_text(json.dumps(meta_out, indent=2), encoding="utf-8")
    size_mb = out_path.stat().st_size / (1024 * 1024)
    print(f"Saved {out_path} ({target_canvas}x{target_canvas}, {size_mb:.2f} MB)")
    return meta_out


def main() -> None:
    parser = argparse.ArgumentParser(description="Fetch latest public Teyvat map PNG.")
    parser.add_argument("--tier", choices=("N2", "N3"), default="N2")
    parser.add_argument("--size", type=int, default=6144)
    args = parser.parse_args()
    build_teyvat_map(res_tier=args.tier, target_canvas=args.size)


if __name__ == "__main__":
    main()
