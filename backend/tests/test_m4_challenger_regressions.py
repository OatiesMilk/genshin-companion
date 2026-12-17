from __future__ import annotations

import asyncio
import json
from pathlib import Path

import httpx

from app.config import DATA_DIR, Settings
from app.main import create_app
from scripts.fetch_material_spawns import DEFAULT_META_PATH, build_spawns_dataset

_FALLBACK_TEYVAT_META = {
    "map_version": "bd70cde160dbd523926208d9fa8961a1",
    "res_tier": "N2",
    "origin_native": [24207, 16411],
    "crop_x0_native": 6601.0,
    "crop_y0_native": 4553.5,
    "side_native": 23661,
    "canvas_size": 6144,
}


def test_build_spawns_dataset_specialty_region_without_leaked_boss_var() -> None:
    """Regression: specialty nodes must not inherit a leaked boss_key loop variable."""
    meta = (
        json.loads(DEFAULT_META_PATH.read_text(encoding="utf-8"))
        if DEFAULT_META_PATH.is_file()
        else _FALLBACK_TEYVAT_META
    )

    # Case 1: Traveler-only input (no boss_drop_key) must not raise UnboundLocalError
    traveler_only = build_spawns_dataset(
        meta=meta,
        characters=[
            {
                "specialty_key": "windwheel_aster",
                "specialty_name": "Windwheel Aster",
                "region": "Mondstadt",
                "boss_drop_key": None,
            }
        ],
        tree_payload={
            "data": {
                "tree": [
                    {"id": 10, "children": [{"id": 101, "name": "Windwheel Aster"}]},
                    {"id": 50, "children": []},
                ]
            }
        },
        points_payload={
            "data": {
                "point_list": [
                    {"id": 1001, "label_id": 101, "x_pos": 0.0, "y_pos": 0.0},
                ]
            }
        },
    )
    assert traveler_only["windwheel_aster"]["nodes"][0]["region"] == "Mondstadt"

    # Case 2: A Mondstadt specialty must keep Mondstadt region even when a Nod-Krai boss exists
    mixed = build_spawns_dataset(
        meta=meta,
        characters=[
            {
                "specialty_key": "cecilia",
                "specialty_name": "Cecilia",
                "region": "Mondstadt",
                "boss_drop_key": "precision_kuuvahki_stamping_die",
                "boss_drop_name": "Precision Kuuvahki Stamping Die",
                "boss_key": "knuckle_duckle",
                "boss_name": "Knuckle Duckle",
            }
        ],
        tree_payload={
            "data": {
                "tree": [
                    {"id": 10, "children": [{"id": 101, "name": "Cecilia"}]},
                    {"id": 50, "children": [{"id": 201, "name": "Knuckle Duckle"}]},
                ]
            }
        },
        points_payload={
            "data": {
                "point_list": [
                    {"id": 999, "label_id": 101, "x_pos": 100.0, "y_pos": 100.0},
                    {"id": 888, "label_id": 201, "x_pos": -1000.0, "y_pos": -1000.0},
                ]
            }
        },
    )
    assert mixed["cecilia"]["nodes"][0]["region"] == "Mondstadt"
    assert mixed["cecilia"]["nodes"][0]["description"].startswith("Mondstadt — ")


def test_material_spawns_json_non_nod_krai_specialties_keep_actual_region() -> None:
    """Regression: cached material_spawns.json must not mislabel Teyvat specialties as Nod-Krai."""
    spawns = json.loads((DATA_DIR / "material_spawns.json").read_text(encoding="utf-8"))
    expected_regions = {
        "cecilia": "Mondstadt",
        "cor_lapis": "Liyue",
        "amakumo_fruit": "Inazuma",
        "sand_grease_pupa": "Sumeru",
        "lakelight_lily": "Fontaine",
        "sprayfeather_gill": "Natlan",
    }
    for mat_key, expected_region in expected_regions.items():
        nodes = spawns[mat_key]["nodes"]
        assert all(n["region"] == expected_region for n in nodes), (
            f"{mat_key} nodes had wrong regions: {sorted({n['region'] for n in nodes})}"
        )


async def test_concurrent_material_node_collects_preserve_idempotency_and_build_counts(
    tmp_path: Path,
) -> None:
    """Regression: concurrent /collect calls must not lose build progress or double-collect."""
    app = create_app(
        Settings(MOCK_MODE=True, DATABASE_PATH=str(tmp_path / "m4_conc.db"))
    )
    async with app.router.lifespan_context(app):
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(
            transport=transport,
            base_url="http://127.0.0.1:8000",
            headers={"X-Genshin-Companion-Action": "api"},
        ) as client:
            build_res = await client.post(
                "/api/planner/builds",
                json={
                    "character_key": "furina",
                    "current_level": 1,
                    "target_level": 90,
                },
            )
            assert build_res.status_code == 201
            overlay = (await client.get("/api/map/materials/lakelight_lily")).json()
            n1, n2, n3, n4 = (overlay["nodes"][i]["node_id"] for i in range(4))

            # 3 concurrent collects on the SAME node -> exactly 1 fresh collect, +1 owned
            same_responses = await asyncio.gather(
                client.post(f"/api/map/materials/lakelight_lily/nodes/{n1}/collect"),
                client.post(f"/api/map/materials/lakelight_lily/nodes/{n1}/collect"),
                client.post(f"/api/map/materials/lakelight_lily/nodes/{n1}/collect"),
            )
            assert all(r.status_code == 200 for r in same_responses)
            already_flags = [r.json()["already_collected"] for r in same_responses]
            assert already_flags.count(False) == 1
            assert already_flags.count(True) == 2

            # 3 concurrent collects on DISTINCT nodes -> all 3 succeed, total owned == 4
            diff_responses = await asyncio.gather(
                client.post(f"/api/map/materials/lakelight_lily/nodes/{n2}/collect"),
                client.post(f"/api/map/materials/lakelight_lily/nodes/{n3}/collect"),
                client.post(f"/api/map/materials/lakelight_lily/nodes/{n4}/collect"),
            )
            assert all(r.status_code == 200 for r in diff_responses)
            assert all(r.json()["already_collected"] is False for r in diff_responses)

            builds = (await client.get("/api/planner/builds")).json()
            lily = next(
                m for m in builds[0]["core_materials"] if m["key"] == "lakelight_lily"
            )
            assert lily["owned"] == 4

            ov_after = (await client.get("/api/map/materials/lakelight_lily")).json()
            assert ov_after["collected_count"] == 4
            assert ov_after["active_timer"]["harvested_count"] == 4
