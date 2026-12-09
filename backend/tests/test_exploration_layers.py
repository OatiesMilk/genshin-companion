"""Offline unit tests for Official Teyvat Exploration Layers."""

from __future__ import annotations

import json
from pathlib import Path

from app.db import Database
from app.services import exploration_layers as layers_service


async def test_exploration_layers_empty_cache_fallback(tmp_path: Path) -> None:
    missing_cache = tmp_path / "does_not_exist.json"
    db = Database(":memory:")
    conn = await db.connect()
    try:
        summaries = await layers_service.list_layer_summaries(conn, cache_path=missing_cache)
        assert [s.layer_key for s in summaries] == [
            "waypoints",
            "domains",
            "oculi",
            "shrines",
            "chests",
        ]
        assert all(s.total_count == 0 and s.collected_count == 0 for s in summaries)
    finally:
        await db.close()


async def test_exploration_layers_collect_uncollect_persists(tmp_path: Path) -> None:
    cache_path = tmp_path / "exploration_layers.json"
    cache_path.write_text(
        json.dumps(
            {
                "source": "test_fixture",
                "layers": {
                    "oculi": {
                        "layer_key": "oculi",
                        "label": "Oculi",
                        "nodes": [
                            {
                                "node_id": "oculi_1",
                                "subtype": "Cryoculus",
                                "x": -1200.5,
                                "y": 2400.0,
                            },
                            {
                                "node_id": "oculi_2",
                                "subtype": "Lunoculus",
                                "x": -900.0,
                                "y": 1950.0,
                            },
                        ],
                    }
                },
            }
        ),
        encoding="utf-8",
    )

    db = Database(":memory:")
    conn = await db.connect()
    try:
        layer0 = await layers_service.get_layer(conn, "oculi", cache_path=cache_path)
        assert layer0.total_count == 2
        assert layer0.collected_count == 0
        assert layer0.nodes[0].subtype == "Cryoculus"

        c_res = await layers_service.set_node_collected(
            conn, "oculi", "oculi_1", collected=True, cache_path=cache_path
        )
        assert c_res.collected is True
        assert c_res.collected_count == 1

        layer1 = await layers_service.get_layer(conn, "oculi", cache_path=cache_path)
        assert layer1.collected_count == 1
        assert next(n for n in layer1.nodes if n.node_id == "oculi_1").collected is True
        assert next(n for n in layer1.nodes if n.node_id == "oculi_2").collected is False

        u_res = await layers_service.set_node_collected(
            conn, "oculi", "oculi_1", collected=False, cache_path=cache_path
        )
        assert u_res.collected is False
        assert u_res.collected_count == 0
    finally:
        await db.close()
