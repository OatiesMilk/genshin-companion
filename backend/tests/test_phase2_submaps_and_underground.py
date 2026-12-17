"""100% offline tests for Phase 2: Sub-Maps, Exploration Layers, and Underground Overlays."""

from __future__ import annotations

import asyncio
import json
import sqlite3
import threading
from pathlib import Path
from unittest.mock import patch

import cv2
import numpy as np
import pytest
from fastapi.testclient import TestClient
from PIL import Image

from app.config import Settings
from app.db import Database
from app.main import create_app
from app.routers.ws import WebSocketHub
from app.schemas.map import UndergroundFloorOverlay
from app.services import exploration_layers as layers_service
from app.services import minimap_cv
from app.services import submaps as submaps_service
from app.services import underground_floors as underground_service
from app.services.minimap_cv import (
    LOST_FIX_REJECTED_FRAMES,
    MinimapTrackerService,
    ReferenceMap,
    detect_underground_minimap_style,
    match_minimap_against_underground_floors,
)
from scripts import fetch_submaps, fetch_underground_overlays


def _make_synthetic_underground_floor_image(size: tuple[int, int] = (240, 180)) -> np.ndarray:
    """Create a textured dark-slate RGBA cave floor PNG with distinct corridor landmarks."""
    w, h = size
    rng = np.random.default_rng(778899)
    bgra = np.zeros((h, w, 4), dtype=np.uint8)
    # Dark slate cave interior inside an irregular polygon
    yy, xx = np.mgrid[0:h, 0:w]
    inside = ((xx - w * 0.5) / (w * 0.42)) ** 2 + ((yy - h * 0.5) / (h * 0.40)) ** 2 <= 1.0
    base = np.full((h, w, 3), (58, 52, 46), dtype=np.float32)
    noise = rng.normal(0.0, 12.0, size=(h, w, 3)).astype(np.float32)
    slate = np.clip(base + noise, 24, 108).astype(np.uint8)

    # Distinct cave corridors & chambers (still low saturation, dark-mid slate value)
    cv2.line(slate, (25, 35), (w - 30, h - 30), (92, 86, 78), thickness=10)
    cv2.line(slate, (30, h - 35), (w - 25, 35), (34, 30, 28), thickness=8)
    cv2.circle(slate, (w // 2, h // 2), 24, (98, 92, 84), thickness=3)
    cv2.circle(slate, (w // 3, h // 3), 14, (28, 25, 22), thickness=-1)
    cv2.rectangle(slate, (w // 2 + 12, h // 2 - 22), (w // 2 + 44, h // 2 + 12), (86, 82, 74), 2)

    bgra[:, :, :3] = slate
    bgra[:, :, 3] = np.where(inside, 255, 0).astype(np.uint8)
    return bgra


def _render_cave_minimap_from_floor(
    floor_bgra: np.ndarray,
    world_bounds: tuple[float, float, float, float],
    wx: float,
    wy: float,
    *,
    world_span: float = 112.0,
) -> np.ndarray:
    """Render a 16:9 1080p frame containing a dark-slate cave minimap patch at (wx, wy)."""
    min_x, min_y, max_x, max_y = world_bounds
    h, w = floor_bgra.shape[:2]
    composited = floor_bgra[:, :, :3].copy()
    composited[floor_bgra[:, :, 3] <= 128] = (38, 35, 32)

    cx = ((wx - min_x) / (max_x - min_x)) * w
    cy = ((max_y - wy) / (max_y - min_y)) * h
    world_per_px = (max_x - min_x) / float(w)
    patch_px = max(16, int(round(world_span / world_per_px)))
    sub = cv2.getRectSubPix(composited, (patch_px, patch_px), (cx, cy))
    minimap = cv2.resize(sub, (256, 256), interpolation=cv2.INTER_LINEAR)

    # Outer HUD border + center arrow (matching game minimap geometry)
    ring_mask = np.zeros((256, 256), dtype=np.uint8)
    cv2.circle(ring_mask, (128, 128), 116, 255, thickness=-1)
    minimap[ring_mask == 0] = (24, 18, 12)
    cv2.circle(minimap, (128, 128), 116, (94, 175, 212), thickness=2)
    arrow = np.array([[128, 113], [119, 138], [128, 132], [137, 138]], dtype=np.int32)
    cv2.fillPoly(minimap, [arrow], (255, 245, 220))

    # Place into a 1920x1080 frame at relative 16:9 minimap coordinates
    frame = np.full((1080, 1920, 3), (24, 22, 20), dtype=np.uint8)
    fcx = 0.090 * 1920
    fcy = 0.124 * 1080
    half = 0.090 * 1080
    x0 = int(round(fcx - half))
    y0 = int(round(fcy - half))
    psize = min(int(round(fcx + half)) - x0, int(round(fcy + half)) - y0)
    resized_mm = cv2.resize(minimap, (psize, psize), interpolation=cv2.INTER_AREA)
    frame[y0 : y0 + psize, x0 : x0 + psize] = resized_mm
    return frame


def test_submap_endpoints_config_reference_and_tiles_offline(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    empty_submaps = tmp_path / "empty_submaps"
    empty_ug = tmp_path / "empty_ug"
    empty_layers = tmp_path / "missing_teyvat_layers.json"

    monkeypatch.setattr(submaps_service, "DEFAULT_SUBMAPS_DIR", empty_submaps)
    monkeypatch.setattr(submaps_service, "DEFAULT_TEYVAT_LAYERS_PATH", empty_layers)
    monkeypatch.setattr(underground_service, "DEFAULT_UNDERGROUND_DIR", empty_ug)

    app = create_app(Settings(_env_file=None, MOCK_MODE=True, DATABASE_PATH=str(tmp_path / "a.db")))
    with TestClient(
        app,
        base_url="http://127.0.0.1:8000",
        headers={"X-Genshin-Companion-Action": "api"},
    ) as client:
        # 1. Canonical 5 submaps returned even when uncached
        submaps_res = client.get("/api/map/submaps")
        assert submaps_res.status_code == 200
        items = submaps_res.json()
        assert [item["map_key"] for item in items] == [
            "teyvat",
            "enkanomiya",
            "chasm_underground",
            "sea_of_bygone_eras",
            "ancient_sacred_mountain",
        ]
        assert all(item["has_reference_map"] is False for item in items)
        assert all(item["has_hd_tiles"] is False for item in items)

        # 2. Invalid map_key -> 404 across config/reference/tiles
        assert client.get("/api/map/config?map_key=invalid_map").status_code == 404
        assert client.get("/api/map/submaps/invalid_map/config").status_code == 404
        assert client.get("/api/map/submaps/invalid_map/reference").status_code == 404
        assert client.get("/api/map/submaps/invalid_map/tiles/0/0/0.png").status_code == 404

        # 3. Uncached reference -> 404; uncached tile -> transparent 256x256 PNG; bad zoom -> 404
        assert client.get("/api/map/submaps/enkanomiya/reference").status_code == 404
        assert client.get("/api/map/submaps/enkanomiya/tiles/7/0/0.png").status_code == 404
        assert client.get("/api/map/submaps/enkanomiya/tiles/-1/0/0.png").status_code == 404
        tile_miss = client.get("/api/map/submaps/enkanomiya/tiles/0/0/0.png")
        assert tile_miss.status_code == 200
        assert tile_miss.headers["content-type"] == "image/png"
        assert tile_miss.content.startswith(b"\x89PNG")

    # 4. Populate synthetic sub-map cache for enkanomiya in tmp_path
    enk_dir = empty_submaps / "enkanomiya"
    enk_dir.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (512, 512), (40, 90, 150)).save(enk_dir / "map.png", format="PNG")
    (enk_dir / "meta.json").write_text(
        json.dumps(
            {
                "map_key": "enkanomiya",
                "map_id": 7,
                "name": "Enkanomiya",
                "map_version": "testver",
                "res_tier": "P0",
                "origin_native": [2048, 2048],
                "crop_x0_native": 0.0,
                "crop_y0_native": 0.0,
                "side_native": 4096.0,
                "canvas_size": 4096,
                "minimap_world_span": 480.0,
            }
        ),
        encoding="utf-8",
    )

    with TestClient(
        app,
        base_url="http://127.0.0.1:8000",
        headers={"X-Genshin-Companion-Action": "api"},
    ) as client:
        cfg = client.get("/api/map/submaps/enkanomiya/config").json()
        assert cfg == client.get("/api/map/config?map_key=enkanomiya").json()
        assert cfg["map_key"] == "enkanomiya"
        assert cfg["has_reference_map"] is True
        assert cfg["reference_url"] == "/api/map/submaps/enkanomiya/reference"
        assert cfg["tiles_url"] == "/api/map/submaps/enkanomiya/tiles/{z}/{x}/{y}.png"
        assert cfg["max_native_zoom"] == 3
        assert cfg["max_zoom"] == 6

        ref_res = client.get("/api/map/submaps/enkanomiya/reference")
        assert ref_res.status_code == 200
        assert ref_res.headers["cache-control"] == "no-cache"
        assert ref_res.content == (enk_dir / "map.png").read_bytes()

        # Out-of-bounds tile short-circuits BEFORE writing to disk cache
        oob_res = client.get("/api/map/submaps/enkanomiya/tiles/0/5/5.png")
        assert oob_res.status_code == 200
        assert oob_res.content.startswith(b"\x89PNG")
        assert not (enk_dir / "tiles" / "0" / "5_5.png").exists()

        # In-bounds tile (z=0, x=-1, y=0 covers lng=[-256, 0], lat=[0, 256])
        ok_tile = client.get("/api/map/submaps/enkanomiya/tiles/0/-1/0.png")
        assert ok_tile.status_code == 200
        assert ok_tile.content.startswith(b"\x89PNG")
        assert (enk_dir / "tiles" / "0" / "-1_0.png").is_file()


@pytest.mark.asyncio
async def test_db_migration_and_submap_exploration_layer_isolation(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    db_path = tmp_path / "legacy_migration.db"
    # Pre-create legacy exploration_node_states table WITHOUT map_key column
    with sqlite3.connect(db_path) as raw_conn:
        raw_conn.execute(
            """
            CREATE TABLE exploration_node_states (
                layer_key TEXT NOT NULL,
                node_id TEXT NOT NULL,
                collected_at TEXT NOT NULL,
                PRIMARY KEY (layer_key, node_id)
            )
            """
        )
        raw_conn.execute(
            "INSERT INTO exploration_node_states (layer_key, node_id, collected_at) "
            "VALUES ('oculi', 'oculi_1', '2026-01-01T00:00:00Z')"
        )
        raw_conn.commit()

    db = Database(str(db_path))
    conn = await db.connect()
    try:
        async with conn.execute("PRAGMA table_info(exploration_node_states)") as cur:
            cols = {row[1] for row in await cur.fetchall()}
        assert "map_key" in cols

        async with conn.execute(
            "SELECT map_key FROM exploration_node_states WHERE node_id = 'oculi_1'"
        ) as cur:
            row = await cur.fetchone()
        assert row is not None and row[0] == "teyvat"
    finally:
        await db.close()

    # Now verify sub-map vs Teyvat isolation through FastAPI endpoints
    submaps_dir = tmp_path / "submaps"
    enk_dir = submaps_dir / "enkanomiya"
    enk_dir.mkdir(parents=True, exist_ok=True)
    (enk_dir / "exploration_layers.json").write_text(
        json.dumps(
            {
                "source": "test_fixture",
                "map_key": "enkanomiya",
                "layers": {
                    "waypoints": {
                        "layer_key": "waypoints",
                        "label": "Waypoints & Statues",
                        "nodes": [
                            {
                                "node_id": "enkanomiya_waypoints_1",
                                "subtype": "Teleport Waypoint",
                                "x": 100.0,
                                "y": 200.0,
                            }
                        ],
                    },
                    "chests": {
                        "layer_key": "chests",
                        "label": "Chests",
                        "nodes": [
                            {
                                "node_id": "enkanomiya_chests_2",
                                "subtype": "Exquisite\xa0Chest",
                                "x": -120.0,
                                "y": 40.0,
                            }
                        ],
                    },
                    "collectibles": {
                        "layer_key": "collectibles",
                        "label": "Collectibles",
                        "nodes": [
                            {
                                "node_id": "enkanomiya_collectibles_3",
                                "subtype": "Key Sigil I",
                                "x": 300.0,
                                "y": -150.0,
                            }
                        ],
                    },
                },
            }
        ),
        encoding="utf-8",
    )

    teyvat_layers = tmp_path / "teyvat_layers.json"
    teyvat_layers.write_text(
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
                                "subtype": "Anemoculus",
                                "x": 500.0,
                                "y": 500.0,
                            }
                        ],
                    }
                },
            }
        ),
        encoding="utf-8",
    )

    monkeypatch.setattr(submaps_service, "DEFAULT_SUBMAPS_DIR", submaps_dir)
    monkeypatch.setattr(layers_service, "DEFAULT_LAYERS_CACHE_PATH", teyvat_layers)

    app = create_app(Settings(_env_file=None, MOCK_MODE=True, DATABASE_PATH=str(db_path)))
    with TestClient(
        app,
        base_url="http://127.0.0.1:8000",
        headers={"X-Genshin-Companion-Action": "api"},
    ) as client:
        # Teyvat default /api/map/layers remains strictly 5 layers
        teyvat_summaries = client.get("/api/map/layers").json()
        assert [s["layer_key"] for s in teyvat_summaries] == [
            "waypoints",
            "domains",
            "oculi",
            "shrines",
            "chests",
        ]
        oculi_sum = next(s for s in teyvat_summaries if s["layer_key"] == "oculi")
        assert oculi_sum["collected_count"] == 1
        assert client.get("/api/map/submaps/teyvat/layers/collectibles").status_code == 404

        # Non-Teyvat sub-map exposes all 6 layers including collectibles
        enk_summaries = client.get("/api/map/submaps/enkanomiya/layers").json()
        assert [s["layer_key"] for s in enk_summaries] == [
            "waypoints",
            "domains",
            "oculi",
            "shrines",
            "chests",
            "collectibles",
        ]
        coll_sum = next(s for s in enk_summaries if s["layer_key"] == "collectibles")
        assert coll_sum["total_count"] == 1

        # \xa0 normalized to space
        chest_layer = client.get("/api/map/submaps/enkanomiya/layers/chests").json()
        assert chest_layer["nodes"][0]["subtype"] == "Exquisite Chest"

        # Collect Key Sigil on Enkanomiya -> does not contaminate Teyvat counts
        collect_res = client.post(
            "/api/map/submaps/enkanomiya/layers/collectibles/nodes/enkanomiya_collectibles_3/collect"
        )
        assert collect_res.status_code == 200
        assert collect_res.json()["collected"] is True
        assert collect_res.json()["collected_count"] == 1

        teyvat_after = client.get("/api/map/layers").json()
        assert all(
            s["collected_count"] == (1 if s["layer_key"] == "oculi" else 0)
            for s in teyvat_after
        )

        # Uncollect works & invalid ids return 404
        uncollect_res = client.post(
            "/api/map/submaps/enkanomiya/layers/collectibles/nodes/enkanomiya_collectibles_3/uncollect"
        )
        assert uncollect_res.status_code == 200
        assert uncollect_res.json()["collected"] is False
        assert uncollect_res.json()["collected_count"] == 0
        assert (
            client.post(
                "/api/map/submaps/enkanomiya/layers/collectibles/nodes/missing_node/collect"
            ).status_code
            == 404
        )


def test_underground_floors_catalog_image_and_cdn_allowlist(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    ug_dir = tmp_path / "underground"
    monkeypatch.setattr(underground_service, "DEFAULT_UNDERGROUND_DIR", ug_dir)

    # CDN allowlist validation
    assert underground_service.is_allowed_cdn_url(
        "https://act-upload.hoyoverse.com/map_manage/2026/test.png"
    )
    assert underground_service.is_allowed_cdn_url(
        "https://act-webstatic.hoyoverse.com/map_manage/test.png"
    )
    assert underground_service.is_allowed_cdn_url("https://static.hoyolab.com/test.png")
    assert not underground_service.is_allowed_cdn_url("http://act-upload.hoyoverse.com/test.png")
    assert not underground_service.is_allowed_cdn_url("https://evil-hoyoverse.com/test.png")
    assert not underground_service.is_allowed_cdn_url("file:///etc/passwd")

    settings = Settings(_env_file=None, MOCK_MODE=True, DATABASE_PATH=str(tmp_path / "ug.db"))
    app = create_app(settings)
    with TestClient(
        app,
        base_url="http://127.0.0.1:8000",
        headers={"X-Genshin-Companion-Action": "api"},
    ) as client:
        # Empty fallback when floors.json absent
        empty_res = client.get("/api/map/underground/floors")
        assert empty_res.status_code == 200
        assert empty_res.json() == {
            "map_key": "teyvat",
            "total_count": 0,
            "cached_image_count": 0,
            "floors": [],
        }
        assert client.get("/api/map/underground/floors/97/image").status_code == 404

    # Write synthetic floors.json + 1 cached PNG and 1 uncached floor
    images_dir = ug_dir / "images"
    images_dir.mkdir(parents=True, exist_ok=True)
    floor_img = _make_synthetic_underground_floor_image((200, 120))
    cv2.imwrite(str(images_dir / "97.png"), floor_img)

    (ug_dir / "floors.json").write_text(
        json.dumps(
            {
                "source": "test",
                "map_key": "teyvat",
                "floors": [
                    {
                        "floor_id": 97,
                        "group_id": 34,
                        "name": "King Deshret B2",
                        "short_name": "B2",
                        "region": "Sumeru",
                        "world_bounds": [-240.0, -1680.0, -40.0, -1560.0],
                        "lat_lng_bounds": [[-105.0, -15.0], [-97.5, -2.5]],
                        "width": 200,
                        "height": 120,
                        "entrance_x": -140.0,
                        "entrance_y": -1620.0,
                        "source_url": "https://act-upload.hoyoverse.com/map_manage/97.png",
                        "local_image": "images/97.png",
                    },
                    {
                        "floor_id": 98,
                        "group_id": 34,
                        "name": "King Deshret B3",
                        "short_name": "B3",
                        "region": "Sumeru",
                        "world_bounds": [-240.0, -1680.0, -40.0, -1560.0],
                        "lat_lng_bounds": [[-105.0, -15.0], [-97.5, -2.5]],
                        "width": 200,
                        "height": 120,
                        "entrance_x": -140.0,
                        "entrance_y": -1620.0,
                        "source_url": "https://act-upload.hoyoverse.com/map_manage/98.png",
                        "local_image": "images/98.png",
                    },
                ],
            }
        ),
        encoding="utf-8",
    )

    with (
        patch("urllib.request.urlopen", side_effect=AssertionError("No network in MOCK_MODE")),
        TestClient(
            app,
            base_url="http://127.0.0.1:8000",
            headers={"X-Genshin-Companion-Action": "api"},
        ) as client,
    ):
        res = client.get("/api/map/underground/floors")
        assert res.status_code == 200
        body = res.json()
        assert body["total_count"] == 2
        assert body["cached_image_count"] == 1
        assert body["floors"][0]["has_local_image"] is True
        assert body["floors"][1]["has_local_image"] is False

        # Non-Teyvat submaps return empty list
        sub_res = client.get("/api/map/underground/floors?map_key=enkanomiya")
        assert sub_res.status_code == 200
        assert sub_res.json()["floors"] == []

        assert client.get("/api/map/underground/floors?map_key=bogus").status_code == 404

        # Cached image serves PNG; uncached image returns 404 without network call
        img_ok = client.get("/api/map/underground/floors/97/image")
        assert img_ok.status_code == 200
        assert img_ok.content.startswith(b"\x89PNG")
        assert client.get("/api/map/underground/floors/98/image").status_code == 404


def test_submap_reference_map_matching_and_tracker_switch_ws(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    submaps_dir = tmp_path / "submaps"
    monkeypatch.setattr(submaps_service, "DEFAULT_SUBMAPS_DIR", submaps_dir)

    # 1. Missing submap in live mode -> ReferenceMap.from_submap returns None
    live_settings = Settings(_env_file=None, MOCK_MODE=False)
    assert ReferenceMap.from_submap(live_settings, "enkanomiya", submaps_dir=submaps_dir) is None

    # 2. Missing submap in MOCK_MODE -> deterministic synthetic atlas with no city_rois
    mock_settings = Settings(_env_file=None, MOCK_MODE=True)
    mock_enk = ReferenceMap.from_submap(mock_settings, "enkanomiya", submaps_dir=submaps_dir)
    assert mock_enk is not None
    assert mock_enk.map_key == "enkanomiya"
    assert mock_enk.city_rois == ()

    # 3. Cached submap PNG matches synthetic minimap patch cleanly (initial global + local ROI)
    chasm_dir = submaps_dir / "chasm_underground"
    chasm_dir.mkdir(parents=True, exist_ok=True)
    synth_chasm = ReferenceMap.build_synthetic_atlas(
        1024, minimap_world_span=480.0, seed=9988, map_key="chasm_underground"
    )
    up_bgr = cv2.resize(synth_chasm.atlas_bgr, (2048, 2048), interpolation=cv2.INTER_LINEAR)
    cv2.imwrite(str(chasm_dir / "map.png"), up_bgr)
    (chasm_dir / "meta.json").write_text(
        json.dumps({"map_key": "chasm_underground", "minimap_world_span": 480.0}),
        encoding="utf-8",
    )

    loaded_chasm = ReferenceMap.from_submap(
        live_settings, "chasm_underground", submaps_dir=submaps_dir
    )
    assert loaded_chasm is not None
    assert loaded_chasm.map_key == "chasm_underground"
    assert loaded_chasm.city_rois == ()

    patch_mm = loaded_chasm.render_synthetic_minimap_patch(-640.0, 520.0, 45.0)
    wx, wy, conf = minimap_cv.match_minimap_to_world(patch_mm, loaded_chasm)
    assert conf >= 0.70
    assert abs(wx - (-640.0)) <= 64.0
    assert abs(wy - 520.0) <= 64.0
    wx2, wy2, conf2 = minimap_cv.match_minimap_to_world(
        patch_mm, loaded_chasm, prev_world_pos=(wx, wy)
    )
    assert conf2 >= 0.75
    assert abs(wx2 - (-640.0)) <= 64.0
    assert abs(wy2 - 520.0) <= 64.0

    # 4. REST + WS tracker /start with region & /tracker/switch
    app = create_app(
        Settings(_env_file=None, MOCK_MODE=True, DATABASE_PATH=str(tmp_path / "trk.db")),
        ws_interval_seconds=60.0,
    )
    with TestClient(
        app,
        base_url="http://127.0.0.1:8000",
        headers={"X-Genshin-Companion-Action": "api"},
    ) as client:
        # Unknown region -> 422
        bad_start = client.post("/api/map/tracker/start", json={"region": "not_a_map"})
        assert bad_start.status_code == 422

        # Untrusted origin on /switch -> 403
        assert (
            client.post(
                "/api/map/tracker/switch",
                json={"map_key": "enkanomiya"},
                headers={"Origin": "https://attacker.invalid"},
            ).status_code
            == 403
        )

        with client.websocket_connect(
            "ws://127.0.0.1:8000/ws",
            headers={"Origin": "http://127.0.0.1:5173"},
        ) as ws:
            ws.receive_json()  # notes_update

            start_res = client.post(
                "/api/map/tracker/start",
                json={"region": "Enkanomiya"},
                headers={"Origin": "http://127.0.0.1:5173"},
            )
            assert start_res.status_code == 200
            assert start_res.json()["active_map_key"] == "enkanomiya"

            enk_positions: list[dict] = []
            for _ in range(10):
                msg = ws.receive_json()
                if msg["type"] == "player_position":
                    enk_positions.append(msg["payload"])
                    break
            assert len(enk_positions) == 1
            assert enk_positions[0]["region"] == "enkanomiya"

            # Switch while running -> resets smoother & switches stream to chasm_underground
            sw_res = client.post(
                "/api/map/tracker/switch",
                json={"map_key": "chasm_underground"},
                headers={"Origin": "http://127.0.0.1:5173"},
            )
            assert sw_res.status_code == 200
            sw_body = sw_res.json()
            assert sw_body["running"] is True
            assert sw_body["active_map_key"] == "chasm_underground"
            assert sw_body["last_position"] is None
            assert sw_body["is_underground"] is False

            saw_chasm_pos = False
            for _ in range(15):
                msg = ws.receive_json()
                if (
                    msg["type"] == "player_position"
                    and msg["payload"]["region"] == "chasm_underground"
                ):
                    saw_chasm_pos = True
                    break
            assert saw_chasm_pos is True

            client.post("/api/map/tracker/stop")


@pytest.mark.asyncio
async def test_live_switch_503_preserves_running_tracker(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    empty_submaps = tmp_path / "empty_live_submaps"
    monkeypatch.setattr(submaps_service, "DEFAULT_SUBMAPS_DIR", empty_submaps)

    atlas = ReferenceMap.build_synthetic_atlas(512)
    ref_path = tmp_path / "teyvat_live.png"
    cv2.imwrite(str(ref_path), atlas.atlas_bgr)

    sample_bgr = atlas.render_synthetic_frame(920.0, 1180.0, 45.0, resolution=(1920, 1080))
    h, w, _ = sample_bgr.shape
    sample_bgra = np.empty((h, w, 4), dtype=np.uint8)
    sample_bgra[:, :, :3] = sample_bgr
    sample_bgra[:, :, 3] = 255

    class _MockLiveMSS:
        def __init__(self) -> None:
            self.monitors = [
                {"left": 0, "top": 0, "width": w, "height": h},
                {"left": 0, "top": 0, "width": w, "height": h},
            ]

        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc, tb):
            return False

        def grab(self, _mon: dict) -> np.ndarray:
            return sample_bgra

    monkeypatch.setattr(minimap_cv.mss, "mss", _MockLiveMSS)

    settings = Settings(
        _env_file=None,
        MOCK_MODE=False,
        MAP_REFERENCE_PATH=str(ref_path),
        DATABASE_PATH=str(tmp_path / "live_sw.db"),
    )
    from app.services.hoyolab import HoyolabService

    app = create_app(
        settings,
        hoyolab_service=HoyolabService(Settings(_env_file=None, MOCK_MODE=True)),
        ws_interval_seconds=60.0,
    )
    with TestClient(
        app,
        base_url="http://127.0.0.1:8000",
        headers={"X-Genshin-Companion-Action": "api"},
    ) as client:
        st = client.post("/api/map/tracker/start", json={"region": "teyvat"})
        assert st.status_code == 200
        assert st.json()["active_map_key"] == "teyvat"

        # Switching to uncached sub-map in live mode fails 503 and preserves running teyvat tracker
        bad_sw = client.post("/api/map/tracker/switch", json={"map_key": "enkanomiya"})
        assert bad_sw.status_code == 503
        after = client.get("/api/map/tracker/status").json()
        assert after["running"] is True
        assert after["active_map_key"] == "teyvat"

        client.post("/api/map/tracker/stop")


@pytest.mark.asyncio
async def test_underground_style_detection_floor_matching_and_fix_lost_reset(
    tmp_path: Path,
) -> None:
    # 1. Style detection: accepts dark-slate cave, rejects bright surface and flat dark menus
    floor_bgra = _make_synthetic_underground_floor_image((260, 180))
    world_bounds = (-250.0, -1690.0, -10.0, -1540.0)
    cave_frame = _render_cave_minimap_from_floor(floor_bgra, world_bounds, -130.0, -1615.0)
    cave_crop = minimap_cv.crop_minimap_from_frame(cave_frame)
    is_cave, slate_ratio = detect_underground_minimap_style(cave_crop)
    assert is_cave is True
    assert slate_ratio >= 0.58

    # Flat dark screen (gray_std < 12.0) rejected
    flat_dark = np.full((256, 256, 3), (38, 35, 32), dtype=np.uint8)
    assert detect_underground_minimap_style(flat_dark) == (False, 0.0)

    # Bright surface atlas frame rejected as underground style
    synth_base = ReferenceMap.build_synthetic_atlas(1024)
    up_2048 = cv2.resize(synth_base.atlas_bgr, (2048, 2048), interpolation=cv2.INTER_LINEAR)
    # Keep surface atlas bright sunlit terrain so dark-slate cave patches stay < 0.60 on surface
    up_2048 = np.clip(up_2048.astype(np.int32) + 85, 115, 245).astype(np.uint8)
    # Add crisp surface landmarks around (-130, -1615) so 112-span minimap crop has high variance
    px_s, py_s = 992, 1428
    cv2.circle(up_2048, (px_s, py_s), 18, (130, 210, 145), -1)
    cv2.line(up_2048, (px_s - 30, py_s - 20), (px_s + 30, py_s + 25), (230, 215, 165), 4)
    cv2.rectangle(up_2048, (px_s - 22, py_s + 5), (px_s - 4, py_s + 24), (115, 165, 215), -1)
    surface_atlas = ReferenceMap.from_bgr(
        up_2048,
        max_dim=2048,
        minimap_world_span=112.0,
        coarse_scale=0.5,
        map_key="teyvat",
    )
    surface_frame = surface_atlas.render_synthetic_frame(-130.0, -1615.0, 90.0)
    surface_crop = minimap_cv.crop_minimap_from_frame(surface_frame)
    is_surf_cave, _ = detect_underground_minimap_style(surface_crop)
    assert is_surf_cave is False

    # 2. Match cave minimap directly against cached floor PNG overlay
    ug_dir = tmp_path / "underground"
    images_dir = ug_dir / "images"
    images_dir.mkdir(parents=True, exist_ok=True)
    cv2.imwrite(str(images_dir / "97.png"), floor_bgra)
    (ug_dir / "floors.json").write_text(
        json.dumps(
            {
                "source": "test",
                "map_key": "teyvat",
                "floors": [
                    {
                        "floor_id": 97,
                        "group_id": 34,
                        "name": "The Mausoleum of King Deshret: Middle Level",
                        "short_name": "B2",
                        "region": "Sumeru",
                        "world_bounds": list(world_bounds),
                        "lat_lng_bounds": [[-105.625, -15.625], [-96.25, -0.625]],
                        "width": 260,
                        "height": 180,
                        "entrance_x": -130.0,
                        "entrance_y": -1615.0,
                        "source_url": "https://act-upload.hoyoverse.com/map_manage/97.png",
                        "local_image": "images/97.png",
                    }
                ],
            }
        ),
        encoding="utf-8",
    )

    floor_obj = UndergroundFloorOverlay(
        floor_id=97,
        group_id=34,
        name="The Mausoleum of King Deshret: Middle Level",
        short_name="B2",
        region="Sumeru",
        world_bounds=world_bounds,
        lat_lng_bounds=((-105.625, -15.625), (-96.25, -0.625)),
        width=260,
        height=180,
        entrance_x=-130.0,
        entrance_y=-1615.0,
        image_url="/api/map/underground/floors/97/image",
        has_local_image=True,
    )
    matched = match_minimap_against_underground_floors(
        cave_crop,
        [floor_obj],
        images_dir,
        minimap_world_span=112.0,
        min_confidence=0.55,
    )
    assert matched is not None
    m_id, m_name, m_wx, m_wy, m_score = matched
    assert m_id == 97
    assert m_name == "The Mausoleum of King Deshret: Middle Level"
    assert m_score >= 0.55
    assert abs(m_wx - (-130.0)) <= 45.0
    assert abs(m_wy - (-1615.0)) <= 45.0

    # 3. End-to-end tracker: surface lock -> underground floor lock -> flat dark fix_lost reset
    ws_hub = WebSocketHub()
    svc = MinimapTrackerService(
        Settings(_env_file=None, MOCK_MODE=False, MAP_CONFIDENCE_THRESHOLD=0.55),
        ws_hub,
        reference_map=surface_atlas,
        submaps_dir=tmp_path / "submaps",
        underground_dir=ug_dir,
    )
    svc._running = True

    p_surf = svc.process_frame(surface_frame)
    assert p_surf is not None
    assert p_surf.is_underground is False
    assert p_surf.active_floor_id is None
    await svc._handle_tick_result(p_surf)

    p_cave = svc.process_frame(cave_frame)
    assert p_cave is not None
    assert p_cave.is_underground is True
    assert p_cave.active_floor_id == 97
    assert p_cave.active_floor_name == "The Mausoleum of King Deshret: Middle Level"
    await svc._handle_tick_result(p_cave)

    st_ug = svc.status()
    assert st_ug.is_underground is True
    assert st_ug.active_floor_id == 97
    assert st_ug.active_floor_name == "The Mausoleum of King Deshret: Middle Level"

    # Blank dark frames trigger fix_lost=True and clear underground state
    blank_frame = np.full((1080, 1920, 3), 24, dtype=np.uint8)
    for _ in range(LOST_FIX_REJECTED_FRAMES + 1):
        assert svc.process_frame(blank_frame) is None
        await svc._handle_tick_result(None)

    st_lost = svc.status()
    assert st_lost.fix_lost is True
    assert st_lost.is_underground is False
    assert st_lost.active_floor_id is None
    assert st_lost.active_floor_name is None
    assert st_lost.last_position is not None and st_lost.last_position.stale is True

    # Resync resets cleanly
    await svc.resync()
    st_resync = svc.status()
    assert st_resync.fix_lost is False
    assert st_resync.last_position is None


def test_extractor_pure_functions_offline() -> None:
    # 1. Submap extractor pure functions
    info_payload = {
        "data": {
            "info": {
                "detail_v2": {
                    "total_size": [4096, 4096],
                    "origin": [2048, 2048],
                    "map_version": "abc123",
                }
            }
        }
    }
    meta = fetch_submaps.build_submap_meta("enkanomiya", 7, "Enkanomiya", info_payload)
    assert meta["side_native"] == 4096.0
    assert meta["crop_x0_native"] == 0.0
    assert meta["canvas_size"] == 4096

    tile0 = Image.new("RGB", (256, 256), (10, 20, 30))
    stitched = fetch_submaps.stitch_submap_image({(0, 0): tile0}, canvas_size=512)
    assert stitched.size == (512, 512)
    assert stitched.getpixel((10, 10)) == (10, 20, 30)

    points = [
        {"id": 101, "label_id": 3, "x_pos": 0.0, "y_pos": 0.0},
        {"id": 102, "label_id": 320, "x_pos": 512.0, "y_pos": -512.0},
        {"id": 103, "label_id": 44, "x_pos": -256.0, "y_pos": 256.0},
    ]
    ds = fetch_submaps.build_submap_layers_dataset("enkanomiya", points, meta)
    assert ds["layers"]["waypoints"]["nodes"][0]["node_id"] == "enkanomiya_waypoints_101"
    assert ds["layers"]["waypoints"]["nodes"][0]["x"] == 0.0
    assert ds["layers"]["collectibles"]["nodes"][0]["subtype"] == "Key Sigil I"
    assert ds["layers"]["chests"]["nodes"][0]["subtype"] == "Exquisite Chest"

    # 2. Underground overlays extractor pure functions
    teyvat_meta = {
        "origin_native": [2048.0, 2048.0],
        "crop_x0_native": 0.0,
        "crop_y0_native": 0.0,
        "side_native": 4096.0,
    }
    pg_payload = {
        "data": {
            "list": [
                {
                    "id": 34,
                    "underground_entrance_x_pos": 512.0,
                    "underground_entrance_y_pos": 512.0,
                    "floors": [
                        {
                            "id": 97,
                            "floor_name": "Deshret B2",
                            "floor_name_short": "B2",
                            "overlay": {
                                "url": "https://act-upload.hoyoverse.com/map_manage/97.png",
                                "l_x": 0.0,
                                "l_y": 256.0,
                                "r_x": 512.0,
                                "r_y": 512.0,
                                "width": 512,
                                "height": 256,
                            },
                        },
                        {
                            "id": 99,
                            "floor_name": "Invalid empty URL",
                            "overlay": {
                                "url": "",
                                "l_x": 0.0,
                                "l_y": 0.0,
                                "r_x": 100.0,
                                "r_y": 100.0,
                                "width": 100,
                                "height": 100,
                            },
                        },
                    ],
                }
            ]
        }
    }
    catalog = fetch_underground_overlays.build_floors_catalog(pg_payload, teyvat_meta)
    assert len(catalog["floors"]) == 1
    f97 = catalog["floors"][0]
    assert f97["floor_id"] == 97
    assert f97["world_bounds"] == [0.0, -1024.0, 1024.0, -512.0]
    assert f97["lat_lng_bounds"] == [[-64.0, 0.0], [-32.0, 64.0]]
    assert f97["region"] == "Sumeru"


@pytest.mark.asyncio
async def test_live_tracker_discards_stale_worker_match_across_switch_and_resync(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Ensure stale worker CV matches from a prior epoch never commit after switch/resync."""
    teyvat_atlas = ReferenceMap.build_synthetic_atlas(512, seed=101, map_key="teyvat")
    teyvat_path = tmp_path / "teyvat_race.png"
    cv2.imwrite(str(teyvat_path), teyvat_atlas.atlas_bgr)

    submaps_dir = tmp_path / "submaps"
    enk_dir = submaps_dir / "enkanomiya"
    enk_dir.mkdir(parents=True, exist_ok=True)
    enk_atlas = ReferenceMap.build_synthetic_atlas(
        512, minimap_world_span=480.0, seed=202, map_key="enkanomiya"
    )
    cv2.imwrite(str(enk_dir / "map.png"), enk_atlas.atlas_bgr)
    (enk_dir / "meta.json").write_text(
        json.dumps({"map_key": "enkanomiya", "minimap_world_span": 480.0}),
        encoding="utf-8",
    )

    dummy_frame = np.zeros((1080, 1920, 3), dtype=np.uint8)
    monkeypatch.setattr(
        minimap_cv,
        "capture_minimap_monitor_frame",
        lambda _monitor_idx: dummy_frame,
    )

    class _RecordingHub(WebSocketHub):
        def __init__(self) -> None:
            super().__init__()
            self.positions: list[dict] = []
            self.statuses: list[dict] = []

        async def broadcast_player_position(self, position) -> None:  # type: ignore[override]
            self.positions.append(position.model_dump(mode="json"))

        async def broadcast_tracker_status(self, tracker_status) -> None:  # type: ignore[override]
            self.statuses.append(tracker_status.model_dump(mode="json"))

    teyvat_entered = threading.Event()
    teyvat_release = threading.Event()
    enk_entered = threading.Event()
    enk_release = threading.Event()
    resync_entered = threading.Event()
    resync_release = threading.Event()
    post_resync_entered = threading.Event()
    post_resync_release = threading.Event()

    call_counter = 0

    def _fake_capture_and_match_snapshot(**kwargs):
        nonlocal call_counter
        call_counter += 1
        idx = call_counter
        active_key = kwargs["active_map_key"]
        if idx == 1:
            assert active_key == "teyvat"
            teyvat_entered.set()
            assert teyvat_release.wait(timeout=5.0)
            return minimap_cv._RawCvMatch(
                x=120.0,
                y=340.0,
                angle=45.0,
                confidence=0.95,
                region="teyvat",
            )
        if idx == 2:
            assert active_key == "enkanomiya"
            enk_entered.set()
            assert enk_release.wait(timeout=5.0)
            return minimap_cv._RawCvMatch(
                x=-500.0,
                y=420.0,
                angle=180.0,
                confidence=0.92,
                region="enkanomiya",
            )
        if idx == 3:
            assert active_key == "enkanomiya"
            resync_entered.set()
            assert resync_release.wait(timeout=5.0)
            return minimap_cv._RawCvMatch(
                x=-510.0,
                y=430.0,
                angle=185.0,
                confidence=0.93,
                region="enkanomiya",
            )
        post_resync_entered.set()
        post_resync_release.wait(timeout=5.0)
        return minimap_cv._RawCvMatch(
            x=-480.0,
            y=410.0,
            angle=190.0,
            confidence=0.94,
            region="enkanomiya",
        )

    monkeypatch.setattr(
        minimap_cv,
        "_capture_and_match_snapshot",
        _fake_capture_and_match_snapshot,
    )

    async def _wait_event(ev: threading.Event) -> None:
        deadline = asyncio.get_running_loop().time() + 5.0
        while not ev.is_set():
            if asyncio.get_running_loop().time() >= deadline:
                raise TimeoutError("Timed out waiting for worker thread event.")
            await asyncio.sleep(0.005)

    hub = _RecordingHub()
    settings = Settings(
        _env_file=None,
        MOCK_MODE=False,
        MAP_REFERENCE_PATH=str(teyvat_path),
        MAP_TRACKER_HZ=10.0,
        MAP_CONFIDENCE_THRESHOLD=0.55,
    )
    service = MinimapTrackerService(
        settings,
        hub,
        submaps_dir=submaps_dir,
        underground_dir=tmp_path / "underground",
    )

    try:
        start_status = await service.start(region="teyvat")
        assert start_status.active_map_key == "teyvat"

        # 1. Pause worker thread inside Teyvat tick, then switch_map("enkanomiya") concurrently.
        await _wait_event(teyvat_entered)
        sw_status = await service.switch_map("enkanomiya")
        assert sw_status.active_map_key == "enkanomiya"
        assert sw_status.last_position is None
        assert service.smoother.current is None
        positions_len_after_switch = len(hub.positions)

        # Release old Teyvat worker thread; loop should discard it and enter Enkanomiya tick.
        teyvat_release.set()
        await _wait_event(enk_entered)

        assert service.status().active_map_key == "enkanomiya"
        assert service._last_position is None
        assert service.smoother.current is None
        assert len(hub.positions) == positions_len_after_switch
        assert not any(p["region"] == "teyvat" for p in hub.positions)

        # 2. Release Enkanomiya tick and confirm it commits cleanly.
        enk_release.set()
        await _wait_event(resync_entered)
        assert service.status().active_map_key == "enkanomiya"
        assert service._last_position is not None
        assert service._last_position.region == "enkanomiya"
        assert service._last_position.x == pytest.approx(-500.0)
        assert service._last_position.y == pytest.approx(420.0)
        assert any(p["region"] == "enkanomiya" for p in hub.positions)

        # 3. Concurrent resync() while Enkanomiya tick #3 pauses -> stale match discarded.
        resync_status = await service.resync()
        assert resync_status.last_position is None
        assert service.smoother.current is None
        positions_len_after_resync = len(hub.positions)

        resync_release.set()
        await _wait_event(post_resync_entered)

        assert service.status().active_map_key == "enkanomiya"
        assert service._last_position is None
        assert service.smoother.current is None
        assert len(hub.positions) == positions_len_after_resync

        post_resync_release.set()
    finally:
        teyvat_release.set()
        enk_release.set()
        resync_release.set()
        post_resync_release.set()
        await service.stop()


def test_cdn_url_allowlist_rejects_userinfo_backslash_and_non_standard_port() -> None:
    """Reject userinfo (@), authority backslashes, and non-443 ports to prevent SSRF bypass."""
    for bad_url in (
        "https://user@act-upload.hoyoverse.com/map_manage/97.png",
        "https://user:pass@act-upload.hoyoverse.com/map_manage/97.png",
        "https://evil.com\\@act-upload.hoyoverse.com/map_manage/97.png",
        "https://act-upload.hoyoverse.com:8443/map_manage/97.png",
    ):
        assert underground_service.is_allowed_cdn_url(bad_url) is False
        assert fetch_underground_overlays._is_allowed_cdn_url(bad_url) is False


def test_underground_path_traversal_and_cdn_redirect_size_caps(
    tmp_path: Path,
    monkeypatch,
) -> None:
    """P2-2 regression: block floor local_image traversal, unsafe CDN redirects, & bad ref MIME."""
    import httpx
    from fastapi.testclient import TestClient

    from app.config import Settings
    from app.main import create_app

    u_dir = tmp_path / "underground"
    u_dir.mkdir(parents=True)
    secret_file = tmp_path / "secret.png"
    secret_file.write_bytes(b"\x89PNG\r\n\x1a\nsecret")

    entry = underground_service.CachedFloorEntry(
        floor_id=501,
        group_id=1,
        name="Test Floor",
        short_name="TF",
        region="Sumeru",
        world_bounds=(0.0, 0.0, 10.0, 10.0),
        lat_lng_bounds=((0.0, 0.0), (10.0, 10.0)),
        width=100,
        height=100,
        entrance_x=None,
        entrance_y=None,
        source_url="https://act-upload.hoyoverse.com/map_manage/501.png",
        local_image="../secret.png",
    )
    resolved = underground_service._floor_image_file(entry, u_dir)
    assert resolved.resolve().is_relative_to(u_dir.resolve())
    assert resolved.name == "501.png"

    redirect_transport = httpx.MockTransport(
        lambda _req: httpx.Response(
            302,
            headers={"Location": "https://evil.example/payload.png"},
        )
    )
    with pytest.raises(ValueError, match="redirect"):
        underground_service.fetch_allowed_cdn_bytes(
            "https://act-upload.hoyoverse.com/map_manage/501.png",
            transport=redirect_transport,
        )

    oversized_transport = httpx.MockTransport(
        lambda _req: httpx.Response(200, content=b"x" * 2048)
    )
    with pytest.raises(ValueError, match="size"):
        underground_service.fetch_allowed_cdn_bytes(
            "https://act-upload.hoyoverse.com/map_manage/501.png",
            max_bytes=512,
            transport=oversized_transport,
        )

    bad_ref = tmp_path / "not_an_image.txt"
    bad_ref.write_text("hello", encoding="utf-8")
    good_ref = tmp_path / "teyvat.png"
    good_ref.write_bytes(b"\x89PNG\r\n\x1a\n")

    app = create_app(Settings(MOCK_MODE=True, DATABASE_PATH=str(tmp_path / "ref_mime.db")))
    with TestClient(
        app,
        base_url="http://127.0.0.1:8000",
        headers={"X-Genshin-Companion-Action": "api"},
    ) as client:
        monkeypatch.setattr(
            "app.routers.map.ReferenceMap.resolve_reference_path",
            staticmethod(lambda _s: bad_ref),
        )
        assert client.get("/api/map/reference").status_code == 415

        monkeypatch.setattr(
            "app.routers.map.ReferenceMap.resolve_reference_path",
            staticmethod(lambda _s: good_ref),
        )
        ok_ref = client.get("/api/map/reference")
        assert ok_ref.status_code == 200
        assert ok_ref.headers.get("content-type", "").startswith("image/png")


@pytest.mark.asyncio
async def test_bright_icy_underground_floor_matching_and_downscaled_latency(
    tmp_path: Path,
) -> None:
    """Wingspan Peak regression: bright icy/teal caverns lock fast without slate style."""
    import time

    # 1. Build a bright high-res icy/teal underground floor (1200x1000, meanV > 150, meanS > 70)
    w, h = 1200, 1000
    floor_bgra = np.zeros((h, w, 4), dtype=np.uint8)
    yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
    b = np.clip(215.0 + 25.0 * np.sin(xx * 0.04 + yy * 0.025), 140, 248)
    g = np.clip(185.0 + 28.0 * np.cos(yy * 0.035 - xx * 0.02), 120, 235)
    r = np.clip(125.0 + 22.0 * np.sin((xx - yy) * 0.03), 75, 190)
    floor_bgra[:, :, 0] = b.astype(np.uint8)
    floor_bgra[:, :, 1] = g.astype(np.uint8)
    floor_bgra[:, :, 2] = r.astype(np.uint8)
    floor_bgra[:, :, 3] = 255
    # Distinct crystal cavern structures & rail lines
    cv2.circle(floor_bgra, (600, 500), 110, (240, 215, 150, 255), thickness=-1)
    cv2.circle(floor_bgra, (600, 500), 65, (150, 115, 70, 255), thickness=-1)
    cv2.line(floor_bgra, (180, 240), (1020, 760), (95, 140, 195, 255), thickness=24)
    cv2.rectangle(floor_bgra, (450, 320), (740, 680), (225, 190, 130, 255), thickness=18)

    world_bounds = (100.0, 2300.0, 580.0, 2700.0)
    cave_frame = _render_cave_minimap_from_floor(floor_bgra, world_bounds, 340.0, 2500.0)
    cave_crop = minimap_cv.crop_minimap_from_frame(cave_frame)

    # Confirm non-slate bright cavern is rejected by dark-slate detector
    is_slate_cave, slate_ratio = detect_underground_minimap_style(cave_crop)
    assert is_slate_cave is False
    assert slate_ratio < 0.25

    ug_dir = tmp_path / "underground"
    images_dir = ug_dir / "images"
    images_dir.mkdir(parents=True, exist_ok=True)
    cv2.imwrite(str(images_dir / "349.png"), floor_bgra)
    (ug_dir / "floors.json").write_text(
        json.dumps(
            {
                "source": "test",
                "map_key": "teyvat",
                "floors": [
                    {
                        "floor_id": 349,
                        "group_id": 90,
                        "name": "Novokitezhgrad Test Cavern",
                        "short_name": "NK",
                        "region": "Snezhnaya",
                        "world_bounds": list(world_bounds),
                        "lat_lng_bounds": [[143.75, 6.25], [168.75, 36.25]],
                        "width": w,
                        "height": h,
                        "entrance_x": 340.0,
                        "entrance_y": 2500.0,
                        "source_url": "https://act-upload.hoyoverse.com/map_manage/349.png",
                        "local_image": "images/349.png",
                    }
                ],
            }
        ),
        encoding="utf-8",
    )

    # Surface atlas with crisp landmarks at (340, 2500) on 2048x2048 canvas
    synth_base = ReferenceMap.build_synthetic_atlas(1024, seed=4242)
    up_2048 = cv2.resize(synth_base.atlas_bgr, (2048, 2048), interpolation=cv2.INTER_LINEAR)
    px_s, py_s = 1109, 399
    cv2.circle(up_2048, (px_s, py_s), 18, (130, 210, 145), -1)
    cv2.line(up_2048, (px_s - 30, py_s - 20), (px_s + 30, py_s + 25), (230, 215, 165), 4)
    cv2.rectangle(up_2048, (px_s - 22, py_s + 5), (px_s - 4, py_s + 24), (115, 165, 215), -1)
    synth_surface = ReferenceMap.from_bgr(
        up_2048,
        max_dim=2048,
        minimap_world_span=112.0,
        coarse_scale=0.5,
        map_key="teyvat",
    )
    surface_frame = synth_surface.render_synthetic_frame(340.0, 2500.0, 0.0)

    ws_hub = WebSocketHub()
    svc = MinimapTrackerService(
        Settings(_env_file=None, MOCK_MODE=True, MAP_CONFIDENCE_THRESHOLD=0.55),
        ws_hub,
        reference_map=synth_surface,
        submaps_dir=tmp_path / "submaps",
        underground_dir=ug_dir,
    )
    svc._running = True

    # 2. Transition from nearby surface position into bright underground floor
    p_surf = svc.process_frame(surface_frame)
    assert p_surf is not None
    assert p_surf.is_underground is False
    await svc._handle_tick_result(p_surf)

    t0 = time.perf_counter()
    p_ug_nearby = svc.process_frame(cave_frame)
    elapsed_ms = (time.perf_counter() - t0) * 1000.0
    assert p_ug_nearby is not None
    assert p_ug_nearby.is_underground is True
    assert p_ug_nearby.active_floor_id == 349
    assert abs(p_ug_nearby.x - 340.0) <= 25.0
    assert abs(p_ug_nearby.y - 2500.0) <= 25.0
    assert elapsed_ms < 2000.0, f"Surface->underground transition took {elapsed_ms:.1f}ms"
    await svc._handle_tick_result(p_ug_nearby)

    # Second tick uses cached downscaled floor + active_floor_id fast path
    t1 = time.perf_counter()
    p_ug_fast = svc.process_frame(cave_frame)
    fast_ms = (time.perf_counter() - t1) * 1000.0
    assert p_ug_fast is not None
    assert p_ug_fast.is_underground is True
    assert p_ug_fast.active_floor_id == 349
    assert fast_ms < 500.0, f"Steady-state underground match took {fast_ms:.1f}ms"

    # 3. Cold start / post-resync also acquires the bright non-slate underground floor
    await svc.resync()
    p_cold = svc.process_frame(cave_frame)
    assert p_cold is not None
    assert p_cold.is_underground is True
    assert p_cold.active_floor_id == 349
    assert abs(p_cold.x - 340.0) <= 25.0
    assert abs(p_cold.y - 2500.0) <= 25.0

