from __future__ import annotations

import argparse
import json
import urllib.request
from pathlib import Path
from typing import Any

BACKEND_DIR = Path(__file__).resolve().parent.parent
DEFAULT_META_PATH = BACKEND_DIR / "data" / "user" / "map" / "teyvat_meta.json"
DEFAULT_CHARACTERS_PATH = BACKEND_DIR / "app" / "data" / "characters_full.json"
DEFAULT_OUT_PATH = BACKEND_DIR / "app" / "data" / "material_spawns.json"

LABEL_TREE_URL = (
    "https://sg-public-api-static.hoyolab.com/common/map_user/ys_obc/v1/map/label/tree"
    "?map_id=2&app_sn=ys_obc&lang=en-us"
)
POINT_LIST_URL = (
    "https://sg-public-api-static.hoyolab.com/common/map_user/ys_obc/v1/map/point/list"
    "?map_id=2&app_sn=ys_obc&lang=en-us"
)

SPECIALTY_RESPAWN_SECONDS = 172800  # 48 hours
BOSS_RESPAWN_SECONDS = 180          # 3 minutes

# Sub-map / off-surface bosses that do not appear on Teyvat surface map_id=2.
# Coordinates point to their canonical Teyvat surface entrance or Snezhnaya arena.
FALLBACK_BOSS_NODES: dict[str, list[dict[str, Any]]] = {
    "bathysmal_vishap_herd": [
        {
            "node_id": "fallback_bathysmal_vishap_herd_1",
            "x": 2677.0,
            "y": -2870.0,
            "region": "Inazuma",
            "description": "Enkanomiya (Watatsumi Sangonomiya Shrine entrance)",
        }
    ],
    "ruin_serpent": [
        {
            "node_id": "fallback_ruin_serpent_1",
            "x": 1126.0,
            "y": -1158.0,
            "region": "Liyue",
            "description": "The Chasm: Underground Mines (surface entrance)",
        }
    ],
    "wavebinder": [
        {
            "node_id": "fallback_wavebinder_1",
            "x": 425.25,
            "y": 2264.74,
            "region": "Snezhnaya",
            "description": "Snezhnaya arena (Wavebinder)",
        }
    ],
}

SPECIALTY_NAME_ALIASES: dict[str, str] = {
    "rukkhashava mushrooms": "rukkhashava mushroom",
}

BOSS_NAME_ALIASES: dict[str, str] = {
    "semi-intransient matrix": "algorithm of semi-intransient matrix of overseer network",
}

BOSS_REGION_MAP: dict[str, str] = {
    "anemo_hypostasis": "Mondstadt",
    "electro_hypostasis": "Mondstadt",
    "cryo_regisvine": "Mondstadt",
    "cryo_hypostasis": "Mondstadt",
    "watcher_fallen_vigil": "Mondstadt",
    "geo_hypostasis": "Liyue",
    "oceanid": "Liyue",
    "pyro_regisvine": "Liyue",
    "primo_geovishap": "Liyue",
    "ruin_serpent": "Liyue",
    "solitary_suanni": "Liyue",
    "maguu_kenki": "Inazuma",
    "perpetual_mechanical_array": "Inazuma",
    "pyro_hypostasis": "Inazuma",
    "hydro_hypostasis": "Inazuma",
    "thunder_manifestation": "Inazuma",
    "golden_wolflord": "Inazuma",
    "bathysmal_vishap_herd": "Inazuma",
    "jadeplume_terrorshroom": "Sumeru",
    "electro_regisvine": "Sumeru",
    "aeonblight_drake": "Sumeru",
    "algorithm_of_semi_intransient_matrix_of_overseer_network": "Sumeru",
    "dendro_hypostasis": "Sumeru",
    "setekh_wenut": "Sumeru",
    "iniquitous_baptist": "Sumeru",
    "icewind_suite": "Fontaine",
    "emperor_of_fire_and_iron": "Fontaine",
    "experimental_field_generator": "Fontaine",
    "millennial_pearl_seahorse": "Fontaine",
    "hydro_tulpa": "Fontaine",
    "legatus_golem": "Fontaine",
    "goldflame_qucusaur_tyrant": "Natlan",
    "gluttonous_yumkasaur_mountain_king": "Natlan",
    "secret_source_automaton_configuration_device": "Natlan",
    "tenebrous_papilla": "Natlan",
    "wayward_hermetic_spiritspeaker": "Natlan",
    "lava_dragon_statue": "Natlan",
    "secret_source_automaton_overseer_device": "Natlan",
    "knuckle_duckle": "Nod-Krai",
    "radiant_moonfly": "Nod-Krai",
    "frostnight_herra": "Nod-Krai",
    "super_heavy_landrover_mechanized_fortress": "Nod-Krai",
    "lord_of_the_hidden_depths_whisperer_of_nightmares": "Nod-Krai",
    "radiant_moongecko": "Nod-Krai",
    "wavebinder": "Snezhnaya",
    "immortal_construct": "Snezhnaya",
    "chimeric_winged_lion": "Snezhnaya",
    "guardian_blade_of_drifting_snow": "Snezhnaya",
}


def detail_v2_to_world(x_pos: float, y_pos: float, meta: dict[str, Any]) -> tuple[float, float]:
    """Convert HoYoLAB detail_v2 coordinates into Teyvat world coordinates [-4096, 4096]."""
    ox, oy = meta["origin_native"]
    crop_x0 = float(meta["crop_x0_native"])
    crop_y0 = float(meta["crop_y0_native"])
    side_native = float(meta["side_native"])

    wx = -4096.0 + ((float(ox) + float(x_pos) - crop_x0) / side_native) * 8192.0
    wy = 4096.0 - ((float(oy) + float(y_pos) - crop_y0) / side_native) * 8192.0
    wx = max(-4096.0, min(4096.0, round(wx, 2)))
    wy = max(-4096.0, min(4096.0, round(wy, 2)))
    return wx, wy


def _fetch_json(url: str) -> dict[str, Any]:
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=30) as resp:
        return json.loads(resp.read().decode("utf-8"))


def _infer_region_from_coords(wx: float, wy: float, default_region: str) -> str:
    if default_region and default_region != "Other":
        return default_region
    if wx > 2400 and wy < -1200:
        return "Inazuma"
    if wx > 1650 and wy > -450:
        return "Mondstadt"
    if wx > 1000 and wy <= -200:
        return "Liyue"
    if wx < -800 and wy < -300:
        return "Natlan"
    if wy > 1600:
        return "Snezhnaya"
    if wx < 0 and wy >= -300:
        return "Nod-Krai"
    if wy > 250:
        return "Fontaine"
    return "Sumeru"


def _collect_group_labels(tree: list[dict[str, Any]], group_id: int) -> dict[str, int]:
    """Return {lowercase_label_name: label_id} for all nodes in a HoYoLAB label group."""
    labels: dict[str, int] = {}

    def _walk(node: dict[str, Any]) -> None:
        name = str(node.get("name") or "").strip()
        lid = node.get("id")
        if name and lid is not None:
            labels[name.lower()] = int(lid)
        for child in node.get("children") or []:
            _walk(child)

    for group in tree:
        if int(group.get("id", -1)) == group_id:
            for child in group.get("children") or []:
                _walk(child)
    return labels


def build_spawns_dataset(
    *,
    meta: dict[str, Any],
    characters: list[dict[str, Any]],
    tree_payload: dict[str, Any],
    points_payload: dict[str, Any],
) -> dict[str, dict[str, Any]]:
    tree = tree_payload["data"]["tree"]
    points = points_payload["data"]["point_list"]

    specialty_labels = _collect_group_labels(tree, 10)
    enemy_labels = _collect_group_labels(tree, 50)

    points_by_label: dict[int, list[dict[str, Any]]] = {}
    for pt in points:
        lid = pt.get("label_id")
        if lid is None:
            continue
        points_by_label.setdefault(int(lid), []).append(pt)

    specialties_needed: dict[str, tuple[str, str]] = {}
    bosses_needed: dict[str, tuple[str, str, str, str]] = {}
    for ch in characters:
        s_key = ch["specialty_key"]
        s_name = ch["specialty_name"]
        ch_reg = ch.get("region") or "Teyvat"
        if s_key not in specialties_needed:
            specialties_needed[s_key] = (s_name, ch_reg)
        else:
            prev_name, prev_reg = specialties_needed[s_key]
            if prev_reg in ("Other", "Snezhnaya", "Teyvat") and ch_reg not in ("Other", "Teyvat"):
                specialties_needed[s_key] = (prev_name, ch_reg)

        bd_key = ch.get("boss_drop_key")
        if bd_key:
            bd_name = ch["boss_drop_name"]
            b_key = ch["boss_key"]
            b_name = ch["boss_name"]
            if bd_key not in bosses_needed:
                bosses_needed[bd_key] = (bd_name, b_key, b_name, ch_reg)

    dataset: dict[str, dict[str, Any]] = {}

    for s_key in sorted(specialties_needed):
        s_name, fallback_reg = specialties_needed[s_key]
        lookup = SPECIALTY_NAME_ALIASES.get(s_name.lower(), s_name.lower())
        lid = specialty_labels.get(lookup)
        raw_pts = points_by_label.get(lid, []) if lid is not None else []

        seen_ids: set[str] = set()
        nodes: list[dict[str, Any]] = []
        sorted_pts = sorted(
            raw_pts,
            key=lambda p: (int(p["id"]) if str(p["id"]).isdigit() else 0, str(p["id"])),
        )
        for pt in sorted_pts:
            nid = str(pt["id"])
            if nid in seen_ids:
                continue
            seen_ids.add(nid)
            wx, wy = detail_v2_to_world(pt["x_pos"], pt["y_pos"], meta)
            reg = _infer_region_from_coords(wx, wy, fallback_reg)
            nodes.append(
                {
                    "node_id": nid,
                    "x": wx,
                    "y": wy,
                    "region": reg,
                    "description": f"{reg} — {s_name} #{len(nodes) + 1}",
                }
            )

        if not nodes:
            raise ValueError(f"No spawn nodes resolved for specialty '{s_name}' ({s_key})")

        dataset[s_key] = {
            "material_key": s_key,
            "material_name": s_name,
            "category": "local_specialty",
            "respawn_seconds": SPECIALTY_RESPAWN_SECONDS,
            "nodes": nodes,
        }

    for bd_key in sorted(bosses_needed):
        bd_name, b_key, b_name, fallback_reg = bosses_needed[bd_key]
        lookup = BOSS_NAME_ALIASES.get(b_name.lower(), b_name.lower())
        lid = enemy_labels.get(lookup)
        raw_pts = points_by_label.get(lid, []) if lid is not None else []

        seen_ids = set()
        nodes = []
        sorted_boss_pts = sorted(
            raw_pts,
            key=lambda p: (int(p["id"]) if str(p["id"]).isdigit() else 0, str(p["id"])),
        )
        for pt in sorted_boss_pts:
            nid = str(pt["id"])
            if nid in seen_ids:
                continue
            seen_ids.add(nid)
            wx, wy = detail_v2_to_world(pt["x_pos"], pt["y_pos"], meta)
            reg = _infer_region_from_coords(wx, wy, fallback_reg)
            nodes.append(
                {
                    "node_id": nid,
                    "x": wx,
                    "y": wy,
                    "region": reg,
                    "description": f"{b_name} ({bd_name})",
                }
            )

        if not nodes and b_key in FALLBACK_BOSS_NODES:
            nodes = [dict(n) for n in FALLBACK_BOSS_NODES[b_key]]

        if not nodes:
            raise ValueError(f"No spawn nodes resolved for boss '{b_name}' ({bd_key})")

        dataset[bd_key] = {
            "material_key": bd_key,
            "material_name": f"{b_name} ({bd_name})",
            "drop_name": bd_name,
            "boss_key": b_key,
            "boss_name": b_name,
            "category": "world_boss",
            "respawn_seconds": BOSS_RESPAWN_SECONDS,
            "nodes": nodes,
        }

    return dict(sorted(dataset.items(), key=lambda kv: kv[0]))


def validate_spawns_dataset(
    spawns: dict[str, Any],
    characters: list[dict[str, Any]],
) -> None:
    if not isinstance(spawns, dict) or not spawns:
        raise ValueError("material_spawns.json must be a non-empty JSON object.")

    boss_key_aliases: dict[str, list[str]] = {}
    for key, entry in spawns.items():
        if entry.get("material_key") != key:
            raise ValueError(
                f"Entry '{key}' has mismatched material_key '{entry.get('material_key')}'"
            )
        nodes = entry.get("nodes")
        if not isinstance(nodes, list) or len(nodes) < 1:
            raise ValueError(f"Material '{key}' must have at least 1 node.")
        for node in nodes:
            x = float(node["x"])
            y = float(node["y"])
            if not (-4096.0 <= x <= 4096.0 and -4096.0 <= y <= 4096.0):
                raise ValueError(
                    f"Node '{node.get('node_id')}' of '{key}' out of bounds: ({x}, {y})"
                )
        b_key = entry.get("boss_key")
        if b_key:
            boss_key_aliases.setdefault(b_key, []).append(key)

    for ch in characters:
        s_key = ch["specialty_key"]
        if s_key not in spawns:
            raise ValueError(
                f"Character '{ch['name']}' specialty_key '{s_key}' missing from dataset"
            )
        bd_key = ch.get("boss_drop_key")
        if bd_key is not None and bd_key not in spawns:
            raise ValueError(
                f"Character '{ch['name']}' boss_drop_key '{bd_key}' missing from dataset"
            )


def run_fetch(
    *,
    meta_path: Path = DEFAULT_META_PATH,
    characters_path: Path = DEFAULT_CHARACTERS_PATH,
    out_path: Path = DEFAULT_OUT_PATH,
    offline: bool = False,
) -> dict[str, Any]:
    characters = json.loads(characters_path.read_text(encoding="utf-8"))
    if not offline:
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
        try:
            tree_payload = _fetch_json(LABEL_TREE_URL)
            points_payload = _fetch_json(POINT_LIST_URL)
            dataset = build_spawns_dataset(
                meta=meta,
                characters=characters,
                tree_payload=tree_payload,
                points_payload=points_payload,
            )
            validate_spawns_dataset(dataset, characters)
            out_path.parent.mkdir(parents=True, exist_ok=True)
            out_path.write_text(
                json.dumps(dataset, indent=2, ensure_ascii=False) + "\n",
                encoding="utf-8",
            )
            print(f"Wrote {len(dataset)} materials to {out_path}")
            return dataset
        except Exception as exc:
            if not out_path.exists():
                raise
            print(f"Live fetch unavailable ({exc}); validating existing {out_path}...")

    if not out_path.exists():
        raise FileNotFoundError(f"Cannot validate offline: {out_path} does not exist.")
    existing = json.loads(out_path.read_text(encoding="utf-8"))
    validate_spawns_dataset(existing, characters)
    print(f"Validated existing {len(existing)} materials in {out_path} (offline mode).")
    return existing


def main() -> None:
    parser = argparse.ArgumentParser(
        description=(
            "Fetch and calibrate Genshin local specialty & world boss spawns "
            "from HoYoLAB detail_v2."
        )
    )
    parser.add_argument(
        "--offline",
        action="store_true",
        help="Validate existing material_spawns.json without network.",
    )
    parser.add_argument("--meta", type=Path, default=DEFAULT_META_PATH)
    parser.add_argument("--characters", type=Path, default=DEFAULT_CHARACTERS_PATH)
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT_PATH)
    args = parser.parse_args()
    run_fetch(
        meta_path=args.meta,
        characters_path=args.characters,
        out_path=args.out,
        offline=args.offline,
    )


if __name__ == "__main__":
    main()
