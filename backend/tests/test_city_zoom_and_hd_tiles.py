"""Offline tests for City-Zoom tracker resync and HD map tile endpoint."""

from __future__ import annotations

import json
from pathlib import Path

from fastapi.testclient import TestClient
from PIL import Image

from app.config import Settings
from app.main import create_app
from app.services import map_tiles as map_tiles_service


def test_tracker_resync_endpoint_resets_smoother(tmp_path: Path) -> None:
    app = create_app(
        Settings(MOCK_MODE=True, DATABASE_PATH=str(tmp_path / "resync.db"))
    )
    with TestClient(
        app,
        base_url="http://127.0.0.1:8000",
        headers={"X-Genshin-Companion-Action": "api"},
    ) as client:
        res = client.post("/api/map/tracker/resync")
        assert res.status_code == 200
        body = res.json()
        assert body["last_position"] is None
        assert body["fix_lost"] is False


def test_hd_tile_endpoint_bounds_and_offline_fallback(tmp_path: Path) -> None:
    app = create_app(
        Settings(MOCK_MODE=True, DATABASE_PATH=str(tmp_path / "tiles.db"))
    )
    with TestClient(
        app,
        base_url="http://127.0.0.1:8000",
        headers={"X-Genshin-Companion-Action": "api"},
    ) as client:
        # Out-of-range zoom returns 404
        assert client.get("/api/map/tiles/9/0/0.png").status_code == 404
        assert client.get("/api/map/tiles/-1/0/0.png").status_code == 404

        # Valid zoom returns a valid 256x256 PNG (transparent fallback in MOCK_MODE)
        ok = client.get("/api/map/tiles/5/0/0.png")
        assert ok.status_code == 200
        assert ok.headers["content-type"] == "image/png"
        assert ok.content.startswith(b"\x89PNG")


def test_hd_tile_composites_from_local_raw_cache_without_network(tmp_path: Path) -> None:
    meta_path = tmp_path / "teyvat_meta.json"
    tiles_dir = tmp_path / "tiles"
    raw_dir = tmp_path / "tiles_raw"
    map_ver = "testver"
    meta_path.write_text(
        json.dumps(
            {
                "map_version": map_ver,
                "res_tier": "N2",
                "origin_native": [1024, 1024],
                "crop_x0_native": 0.0,
                "crop_y0_native": 0.0,
                "side_native": 2048.0,
                "canvas_size": 1024,
            }
        ),
        encoding="utf-8",
    )

    # Populate a local raw P0 tile at (col=0, row=0) -> solid blue
    tier_dir = raw_dir / map_ver / "P0"
    tier_dir.mkdir(parents=True, exist_ok=True)
    Image.new("RGBA", (256, 256), (20, 120, 220, 255)).save(
        tier_dir / "0_0.webp", format="WEBP"
    )

    # At z=5, tx=-32, ty=-32 maps to u=[0, 1/64], v=[0, 1/64] -> inside raw tile (0, 0)
    png_bytes = map_tiles_service.get_hd_map_tile(
        5,
        -32,
        -32,
        allow_network=False,
        meta_path=meta_path,
        tiles_dir=tiles_dir,
        raw_dir=raw_dir,
    )
    assert png_bytes.startswith(b"\x89PNG")
    assert (tiles_dir / map_ver / "5" / "-32_-32.png").exists()


def test_load_teyvat_meta_rejects_invalid_map_version(tmp_path: Path) -> None:
    """P2-2 regression: reject path-traversal map_version values in teyvat_meta.json."""
    bad_meta = tmp_path / "teyvat_meta.json"
    bad_meta.write_text(
        json.dumps(
            {
                "map_version": "../../evil",
                "crop_x0_native": 0,
                "crop_y0_native": 0,
                "side_native": 1024,
            }
        ),
        encoding="utf-8",
    )
    assert map_tiles_service.load_teyvat_meta(bad_meta) is None
    assert map_tiles_service.is_safe_map_version("v42_rel-1") is True
    assert map_tiles_service.is_safe_map_version("../evil") is False
