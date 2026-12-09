"""Fetch & calibrate public Teyvat underground floor overlays from HoYoLAB.

100% passive and read-only: queries only HoYoLAB's public static v2 point_group JSON
(zero cookies, zero login, zero game access) and caches calibrated overlays under:
    backend/data/user/map/underground/
"""

from __future__ import annotations

import argparse
import concurrent.futures
import io
import json
import sys
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

from PIL import Image

BACKEND_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_META_PATH = BACKEND_ROOT / "data" / "user" / "map" / "teyvat_meta.json"
DEFAULT_UNDERGROUND_DIR = BACKEND_ROOT / "data" / "user" / "map" / "underground"

POINT_GROUP_URL = (
    "https://sg-public-api-static.hoyolab.com/common/map_user/ys_obc/v2/map/point_group"
    "?map_id=2&app_sn=ys_obc&lang=en-us"
)

_ALLOWED_CDN_HOSTS: frozenset[str] = frozenset(
    {
        "act-upload.hoyoverse.com",
        "act-webstatic.hoyoverse.com",
    }
)


def _is_allowed_cdn_url(url: str) -> bool:
    if not url or not isinstance(url, str):
        return False
    if any(ch.isspace() or ord(ch) < 32 or ord(ch) == 127 for ch in url):
        return False
    try:
        parsed = urllib.parse.urlparse(url)
    except Exception:
        return False
    if parsed.scheme != "https" or not parsed.netloc:
        return False
    if parsed.username is not None or parsed.password is not None or "@" in parsed.netloc:
        return False
    if "\\" in parsed.netloc:
        return False
    try:
        port = parsed.port
    except ValueError:
        return False
    if port not in (None, 443):
        return False
    host = (parsed.hostname or "").lower().rstrip(".")
    if not host:
        return False
    if parsed.netloc.lower().split(":")[0].rstrip(".") != host:
        return False
    if not all(
        label and all("a" <= c <= "z" or "0" <= c <= "9" or c == "-" for c in label)
        for label in host.split(".")
    ):
        return False
    if host in _ALLOWED_CDN_HOSTS:
        return True
    return host.endswith(".hoyolab.com") or host.endswith(".hoyoverse.com")


def load_teyvat_meta(meta_path: Path = DEFAULT_META_PATH) -> dict[str, Any]:
    if not meta_path.is_file():
        raise FileNotFoundError(
            f"Map calibration metadata not found at {meta_path}. "
            "Run backend/scripts/fetch_teyvat_map.py first."
        )
    return json.loads(meta_path.read_text(encoding="utf-8"))


def hoyolab_point_to_world(
    x_pos: float,
    y_pos: float,
    meta: dict[str, Any],
) -> tuple[float, float]:
    ox, oy = meta["origin_native"]
    crop_x0 = float(meta["crop_x0_native"])
    crop_y0 = float(meta["crop_y0_native"])
    side = float(meta["side_native"])

    nx = (float(ox) + float(x_pos) - crop_x0) / side
    ny = (float(oy) + float(y_pos) - crop_y0) / side
    wx = round(-4096.0 + nx * 8192.0, 2)
    wy = round(4096.0 - ny * 8192.0, 2)
    return wx, wy


def infer_region_from_world(x: float, y: float) -> str:
    """Match frontend/src/lib/mapCoords.ts region bounding heuristics."""
    if y >= 1500 and -1600 <= x <= 1400:
        return "Snezhnaya"
    if x >= 1800 and y <= -1350:
        return "Inazuma"
    if x >= 1600 and -420 <= y <= 650:
        return "Mondstadt"
    if 880 <= x < 2350 and -1350 <= y < 350:
        return "Liyue"
    if -300 <= x < 880 and -420 <= y < 1500:
        return "Fontaine"
    if -2400 <= x < -900 and -380 <= y < 1550:
        return "Nod-Krai"
    if -850 <= x <= 1150 and -2200 <= y < -420:
        return "Sumeru"
    if x < -800 and -2300 <= y < -380:
        return "Natlan"
    return "Teyvat"


def build_floors_catalog(
    point_group_payload: dict[str, Any],
    meta: dict[str, Any],
) -> dict[str, Any]:
    raw_groups = point_group_payload.get("data", {}).get("list", [])
    if not isinstance(raw_groups, list):
        raise ValueError("Unexpected HoYoLAB point_group format.")

    floors_out: list[dict[str, Any]] = []
    seen_floor_ids: set[int] = set()

    for group in raw_groups:
        if not isinstance(group, dict):
            continue
        try:
            group_id = int(group["id"])
        except (KeyError, TypeError, ValueError):
            continue

        ent_x_raw = group.get("underground_entrance_x_pos")
        ent_y_raw = group.get("underground_entrance_y_pos")
        entrance_x: float | None = None
        entrance_y: float | None = None
        if ent_x_raw is not None and ent_y_raw is not None:
            try:
                ex, ey = hoyolab_point_to_world(float(ent_x_raw), float(ent_y_raw), meta)
                if -4096.0 <= ex <= 4096.0 and -4096.0 <= ey <= 4096.0:
                    entrance_x, entrance_y = ex, ey
            except (TypeError, ValueError):
                pass

        for floor in group.get("floors") or []:
            if not isinstance(floor, dict):
                continue
            try:
                floor_id = int(floor["id"])
            except (KeyError, TypeError, ValueError):
                continue
            if floor_id in seen_floor_ids:
                continue

            overlay = floor.get("overlay")
            if not isinstance(overlay, dict):
                continue
            source_url = str(overlay.get("url") or "").strip()
            if not source_url or not _is_allowed_cdn_url(source_url):
                continue

            try:
                width = int(overlay["width"])
                height = int(overlay["height"])
                l_x = float(overlay["l_x"])
                l_y = float(overlay["l_y"])
                r_x = float(overlay["r_x"])
                r_y = float(overlay["r_y"])
            except (KeyError, TypeError, ValueError):
                continue

            if width <= 0 or height <= 0:
                continue

            west_wx, north_wy = hoyolab_point_to_world(l_x, l_y, meta)
            east_wx, south_wy = hoyolab_point_to_world(r_x, r_y, meta)

            if east_wx <= west_wx or north_wy <= south_wy:
                continue
            if (
                west_wx < -4096.0
                or east_wx > 4096.0
                or south_wy < -4096.0
                or north_wy > 4096.0
            ):
                continue

            center_x = (west_wx + east_wx) * 0.5
            center_y = (south_wy + north_wy) * 0.5
            region = infer_region_from_world(center_x, center_y)

            name = str(floor.get("floor_name") or f"Floor {floor_id}").replace("\xa0", " ").strip()
            short_name = (
                str(floor.get("floor_name_short") or "").replace("\xa0", " ").strip()
            )

            seen_floor_ids.add(floor_id)
            floors_out.append(
                {
                    "floor_id": floor_id,
                    "group_id": group_id,
                    "name": name,
                    "short_name": short_name,
                    "region": region,
                    "world_bounds": [west_wx, south_wy, east_wx, north_wy],
                    "lat_lng_bounds": [
                        [round(south_wy / 16.0, 4), round(west_wx / 16.0, 4)],
                        [round(north_wy / 16.0, 4), round(east_wx / 16.0, 4)],
                    ],
                    "width": width,
                    "height": height,
                    "entrance_x": entrance_x,
                    "entrance_y": entrance_y,
                    "source_url": source_url,
                    "local_image": f"images/{floor_id}.png",
                }
            )

    floors_out.sort(key=lambda item: (item["group_id"], item["floor_id"]))
    return {
        "source": "hoyolab_v2_point_group_public",
        "map_key": "teyvat",
        "floors": floors_out,
    }


def _fetch_json(url: str, timeout: int = 30) -> dict[str, Any]:
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def _download_floor_png(
    floor: dict[str, Any],
    images_dir: Path,
    timeout: int = 20,
) -> tuple[int, bool]:
    floor_id = int(floor["floor_id"])
    url = str(floor["source_url"])
    target = images_dir / f"{floor_id}.png"
    if target.is_file() and target.stat().st_size > 0:
        return floor_id, True
    if not _is_allowed_cdn_url(url):
        return floor_id, False

    try:
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read()
        with Image.open(io.BytesIO(raw)) as img:
            rgba = img.convert("RGBA")
        target.parent.mkdir(parents=True, exist_ok=True)
        tmp = target.with_suffix(".png.tmp")
        rgba.save(tmp, format="PNG")
        tmp.replace(target)
        return floor_id, True
    except Exception:
        return floor_id, False


def fetch_and_save_underground_overlays(
    *,
    meta_path: Path = DEFAULT_META_PATH,
    underground_dir: Path = DEFAULT_UNDERGROUND_DIR,
    metadata_only: bool = False,
    limit: int | None = None,
    workers: int = 16,
) -> dict[str, Any]:
    meta = load_teyvat_meta(meta_path)
    payload = _fetch_json(POINT_GROUP_URL)
    catalog = build_floors_catalog(payload, meta)
    if limit is not None and limit >= 0:
        catalog["floors"] = catalog["floors"][:limit]

    underground_dir.mkdir(parents=True, exist_ok=True)
    floors_path = underground_dir / "floors.json"
    floors_path.write_text(
        json.dumps(catalog, indent=2, ensure_ascii=False),
        encoding="utf-8",
    )
    print(f"Saved {len(catalog['floors'])} underground floors to {floors_path}")

    downloaded = 0
    if not metadata_only and catalog["floors"]:
        images_dir = underground_dir / "images"
        with concurrent.futures.ThreadPoolExecutor(max_workers=max(1, workers)) as pool:
            for _fid, ok in pool.map(
                lambda f: _download_floor_png(f, images_dir), catalog["floors"]
            ):
                if ok:
                    downloaded += 1
        print(f"Cached {downloaded}/{len(catalog['floors'])} underground floor PNGs.")

    return {"total_floors": len(catalog["floors"]), "downloaded_images": downloaded}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Fetch and calibrate public Teyvat underground floor overlays."
    )
    parser.add_argument("--meta", type=Path, default=DEFAULT_META_PATH)
    parser.add_argument("--output-dir", type=Path, default=DEFAULT_UNDERGROUND_DIR)
    parser.add_argument("--metadata-only", action="store_true")
    parser.add_argument("--limit", type=int, default=None)
    parser.add_argument("--workers", type=int, default=16)
    args = parser.parse_args(argv)

    fetch_and_save_underground_overlays(
        meta_path=args.meta,
        underground_dir=args.output_dir,
        metadata_only=args.metadata_only,
        limit=args.limit,
        workers=args.workers,
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
