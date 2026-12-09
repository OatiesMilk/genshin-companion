"""Fetch & calibrate official Teyvat exploration layers from HoYoLAB's public map API.

100% passive and read-only: queries only HoYoLAB's public static Teyvat Interactive Map JSON
(no cookies, no login, no game access) and saves a local calibrated cache to:
    backend/data/user/map/exploration_layers.json

Coordinates are transformed 1:1 into Genshin Companion's [-4096, +4096] world bounds
using backend/data/user/map/teyvat_meta.json.
"""

from __future__ import annotations

import argparse
import json
import sys
import urllib.request
from pathlib import Path
from typing import Any

BACKEND_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_META_PATH = BACKEND_ROOT / "data" / "user" / "map" / "teyvat_meta.json"
DEFAULT_OUTPUT_PATH = BACKEND_ROOT / "data" / "user" / "map" / "exploration_layers.json"

HOYOLAB_POINT_LIST_URL = (
    "https://sg-public-api-static.hoyolab.com/common/map_user/ys_obc/v1/map/point/list"
    "?map_id=2&app_sn=ys_obc&lang=en-us"
)

# Official HoYoLAB label_id -> (layer_key, subtype_label)
LAYER_LABEL_MAP: dict[int, tuple[str, str]] = {
    # Waypoints & Statues
    2: ("waypoints", "Statue of The Seven"),
    3: ("waypoints", "Teleport Waypoint"),
    # Domains
    154: ("domains", "Domain"),
    # Oculi (Mondstadt -> Snezhnaya)
    5: ("oculi", "Anemoculus"),
    6: ("oculi", "Geoculus"),
    194: ("oculi", "Electroculus"),
    403: ("oculi", "Dendroculus"),
    508: ("oculi", "Hydroculus"),
    626: ("oculi", "Pyroculus"),
    694: ("oculi", "Lunoculus"),
    833: ("oculi", "Cryoculus"),
    # Shrines of Depths (Mondstadt -> Snezhnaya)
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
}

LAYER_DISPLAY_NAMES: dict[str, str] = {
    "waypoints": "Waypoints & Statues",
    "domains": "Domains",
    "oculi": "Oculi",
    "shrines": "Shrines of Depths",
    "chests": "Chests",
}


def load_teyvat_meta(meta_path: Path) -> dict[str, Any]:
    if not meta_path.exists():
        raise FileNotFoundError(
            f"Map calibration metadata not found at {meta_path}. "
            "Run backend/scripts/fetch_teyvat_map.py first."
        )
    return json.loads(meta_path.read_text(encoding="utf-8"))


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


def fetch_hoyolab_points(timeout: int = 30) -> list[dict[str, Any]]:
    req = urllib.request.Request(
        HOYOLAB_POINT_LIST_URL,
        headers={"User-Agent": "Mozilla/5.0"},
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        payload = json.loads(resp.read().decode("utf-8"))
    points = payload.get("data", {}).get("point_list", [])
    if not isinstance(points, list):
        raise ValueError("Unexpected HoYoLAB point_list format.")
    return points


def build_layers_dataset(
    points: list[dict[str, Any]],
    meta: dict[str, Any],
) -> dict[str, Any]:
    grouped: dict[str, list[dict[str, Any]]] = {k: [] for k in LAYER_DISPLAY_NAMES}

    for pt in points:
        try:
            label_id = int(pt.get("label_id", -1))
        except (TypeError, ValueError):
            continue
        mapping = LAYER_LABEL_MAP.get(label_id)
        if mapping is None:
            continue

        layer_key, subtype = mapping
        try:
            x_pos = float(pt["x_pos"])
            y_pos = float(pt["y_pos"])
            pt_id = int(pt["id"])
        except (KeyError, TypeError, ValueError):
            continue

        coords = hoyolab_point_to_world(x_pos, y_pos, meta)
        if coords is None:
            continue
        wx, wy = coords
        grouped[layer_key].append(
            {
                "node_id": f"{layer_key}_{pt_id}",
                "subtype": subtype,
                "x": wx,
                "y": wy,
            }
        )

    layers_out: dict[str, Any] = {}
    for layer_key, display_name in LAYER_DISPLAY_NAMES.items():
        nodes = sorted(grouped[layer_key], key=lambda item: item["node_id"])
        layers_out[layer_key] = {
            "layer_key": layer_key,
            "label": display_name,
            "nodes": nodes,
        }

    return {
        "source": "hoyolab_detail_v2_public",
        "layers": layers_out,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Fetch and calibrate official Teyvat exploration layers from HoYoLAB."
    )
    parser.add_argument("--meta", type=Path, default=DEFAULT_META_PATH)
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT_PATH)
    args = parser.parse_args(argv)

    meta = load_teyvat_meta(args.meta)
    print("Fetching HoYoLAB public Teyvat point_list (read-only, no cookies)...")
    points = fetch_hoyolab_points()
    print(f"Loaded {len(points):,} raw points; calibrating target layers...")

    dataset = build_layers_dataset(points, meta)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(
        json.dumps(dataset, separators=(",", ":"), ensure_ascii=False),
        encoding="utf-8",
    )

    for layer_key, entry in dataset["layers"].items():
        print(f"  - {layer_key:10s} ({entry['label']}): {len(entry['nodes']):,} nodes")
    print(f"Saved calibrated layers to {args.output}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
