from __future__ import annotations

import asyncio
from pathlib import Path

import cv2
import numpy as np
import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app
from app.routers.ws import WebSocketHub
from app.services import minimap_cv
from app.services.hoyolab import HoyolabService
from app.services.minimap_cv import (
    LOST_FIX_REJECTED_FRAMES,
    MinimapTrackerService,
    ReferenceMap,
)


def test_live_mode_rejects_missing_reference_map_and_serves_configured_map(
    tmp_path: Path,
) -> None:
    # 1. Live mode with empty MAP_REFERENCE_PATH must fail start with 503 (never fallback to synth)
    settings_missing = Settings(
        _env_file=None,
        MOCK_MODE=False,
        MAP_REFERENCE_PATH="",
        DATABASE_PATH=str(tmp_path / "missing_ref.db"),
    )
    offline_notes = HoyolabService(Settings(_env_file=None, MOCK_MODE=True))
    app_missing = create_app(settings_missing, hoyolab_service=offline_notes)

    with TestClient(
        app_missing,
        base_url="http://127.0.0.1:8000",
        headers={"X-Genshin-Companion-Action": "api"},
    ) as client:
        cfg = client.get("/api/map/config")
        assert cfg.status_code == 200
        assert cfg.json()["has_reference_map"] is False
        assert cfg.json()["reference_url"] is None

        assert client.get("/api/map/reference").status_code == 404

        start_res = client.post("/api/map/tracker/start")
        assert start_res.status_code == 503
        assert "MAP_REFERENCE_PATH" in start_res.json()["detail"]

        st = client.get("/api/map/tracker/status").json()
        assert st["running"] is False
        assert st["last_error"] is not None

    # 2. Configured shared reference map image is served to frontend AND matched by CV 1:1
    atlas = ReferenceMap.build_synthetic_atlas(512)
    ref_path = tmp_path / "shared_teyvat.png"
    assert cv2.imwrite(str(ref_path), atlas.atlas_bgr)

    settings_shared = Settings(
        _env_file=None,
        MOCK_MODE=False,
        MAP_REFERENCE_PATH=str(ref_path),
        DATABASE_PATH=str(tmp_path / "shared_ref.db"),
    )
    app_shared = create_app(settings_shared, hoyolab_service=offline_notes)

    with TestClient(
        app_shared,
        base_url="http://127.0.0.1:8000",
        headers={"X-Genshin-Companion-Action": "api"},
    ) as client:
        cfg = client.get("/api/map/config").json()
        assert cfg["has_reference_map"] is True
        assert cfg["reference_url"] == "/api/map/reference"

        img_resp = client.get("/api/map/reference")
        assert img_resp.status_code == 200
        assert img_resp.content == ref_path.read_bytes()

        # Verify a minimap landmark crop at Mondstadt Gate (1120, 1420) matches back to (1120, 1420)
        loaded_ref = ReferenceMap.from_settings(settings_shared)
        assert loaded_ref is not None
        landmark_x, landmark_y = 1120.0, 1420.0
        minimap_patch = loaded_ref.render_synthetic_minimap_patch(landmark_x, landmark_y, 90.0)
        matched_x, matched_y, conf = minimap_cv.match_minimap_to_world(minimap_patch, loaded_ref)
        assert conf >= 0.75
        assert abs(matched_x - landmark_x) <= 64.0
        assert abs(matched_y - landmark_y) <= 64.0


def test_mock_tracker_survives_high_confidence_threshold_095_and_stops_cleanly(
    tmp_path: Path,
) -> None:
    settings = Settings(
        _env_file=None,
        MOCK_MODE=True,
        MAP_CONFIDENCE_THRESHOLD=0.95,
        MAP_TRACKER_HZ=10.0,
        DATABASE_PATH=str(tmp_path / "mock_095.db"),
    )
    app = create_app(settings)

    with TestClient(
        app,
        base_url="http://127.0.0.1:8000",
        headers={"X-Genshin-Companion-Action": "api"},
    ) as client:
        start = client.post("/api/map/tracker/start")
        assert start.status_code == 200
        assert start.json()["running"] is True

        # Let several mock ticks run with threshold=0.95 (first sample has confidence 0.92)
        import time

        time.sleep(0.35)

        mid_status = client.get("/api/map/tracker/status").json()
        assert mid_status["running"] is True
        assert mid_status["last_error"] is None

        stop = client.post("/api/map/tracker/stop")
        assert stop.status_code == 200
        assert stop.json()["running"] is False
        assert stop.json()["last_error"] is None


@pytest.mark.asyncio
async def test_valid_occluded_valid_sequence_marks_stale_and_recovers() -> None:
    atlas = ReferenceMap.build_synthetic_atlas(512)
    settings = Settings(
        _env_file=None,
        MOCK_MODE=False,
        MAP_CONFIDENCE_THRESHOLD=0.55,
    )
    ws_hub = WebSocketHub()
    pos_events: list[dict] = []
    status_events: list[dict] = []

    async def capture_pos(pos) -> None:
        pos_events.append(pos.model_dump(mode="json"))

    async def capture_status(st) -> None:
        status_events.append(st.model_dump(mode="json"))

    ws_hub.broadcast_player_position = capture_pos  # type: ignore[method-assign]
    ws_hub.broadcast_tracker_status = capture_status  # type: ignore[method-assign]

    service = MinimapTrackerService(settings, ws_hub, reference_map=atlas)
    service._running = True

    # Build a valid 1080p frame containing the minimap at (1120, 1420)
    valid_frame = atlas.render_synthetic_frame(1120.0, 1420.0, 45.0, resolution=(1920, 1080))
    # Build an occluded/menu frame (uniform dark slate)
    occluded_frame = np.full((1080, 1920, 3), 24, dtype=np.uint8)

    # 1. Valid fix
    p1 = service.process_frame(valid_frame)
    assert p1 is not None
    await service._handle_tick_result(p1)
    assert service.status().fix_lost is False
    assert service.status().last_position is not None
    assert service.status().last_position.stale is False
    assert pos_events[-1]["stale"] is False

    # 2. Sustained occluded frames -> transitions to fix_lost=True and stale=True
    for _ in range(LOST_FIX_REJECTED_FRAMES + 1):
        p_occ = service.process_frame(occluded_frame)
        assert p_occ is None
        await service._handle_tick_result(p_occ)

    lost_st = service.status()
    assert lost_st.fix_lost is True
    assert lost_st.last_position is not None
    assert lost_st.last_position.stale is True
    assert lost_st.last_position.confidence == 0.0
    assert pos_events[-1]["stale"] is True
    assert status_events[-1]["fix_lost"] is True

    # 3. Valid frame returns -> recovers immediately
    p_rec = service.process_frame(valid_frame)
    assert p_rec is not None
    await service._handle_tick_result(p_rec)
    rec_st = service.status()
    assert rec_st.fix_lost is False
    assert rec_st.last_position is not None
    assert rec_st.last_position.stale is False
    assert rec_st.last_position.confidence >= 0.55
    assert pos_events[-1]["stale"] is False
    assert status_events[-1]["fix_lost"] is False
    await asyncio.sleep(0)


def test_custom_route_order_create_reorder_and_persists_across_restart(tmp_path: Path) -> None:
    db_path = tmp_path / "route_persist.db"
    settings = Settings(_env_file=None, MOCK_MODE=True, DATABASE_PATH=str(db_path))

    with TestClient(
        create_app(settings),
        base_url="http://127.0.0.1:8000",
        headers={"X-Genshin-Companion-Action": "api"},
    ) as client:
        r1 = client.post(
            "/api/map/pins",
            json={
                "title": "Mushroom Spot A",
                "category": "specialty",
                "region": "Mondstadt",
                "x": 1100.0,
                "y": 1450.0,
                "route_order": 1,
            },
        )
        assert r1.status_code == 201
        pin_id = r1.json()["id"]
        assert r1.json()["route_order"] == 1

        # Reorder via PATCH
        r2 = client.patch(f"/api/map/pins/{pin_id}", json={"route_order": 3})
        assert r2.status_code == 200
        assert r2.json()["route_order"] == 3

    # Verify persistence across fresh app / DB restart
    with TestClient(
        create_app(settings),
        base_url="http://127.0.0.1:8000",
        headers={"X-Genshin-Companion-Action": "api"},
    ) as client2:
        pins = client2.get("/api/map/pins").json()
        matched = [p for p in pins if p["id"] == pin_id]
        assert len(matched) == 1
        assert matched[0]["route_order"] == 3


@pytest.mark.asyncio
async def test_blank_frames_rejected_and_recover_even_when_confidence_threshold_is_zero() -> None:
    atlas = ReferenceMap.build_synthetic_atlas(512)
    settings = Settings(
        _env_file=None,
        MOCK_MODE=False,
        MAP_CONFIDENCE_THRESHOLD=0.0,
    )
    ws_hub = WebSocketHub()
    service = MinimapTrackerService(settings, ws_hub, reference_map=atlas)
    service._running = True

    valid_frame = atlas.render_synthetic_frame(1120.0, 1408.0, 45.0, resolution=(1920, 1080))
    blank_frame = np.full((1080, 1920, 3), 24, dtype=np.uint8)

    p1 = service.process_frame(valid_frame)
    assert p1 is not None
    await service._handle_tick_result(p1)
    saved_x, saved_y = p1.x, p1.y
    assert abs(saved_x - 1120.0) <= 64.0
    assert abs(saved_y - 1408.0) <= 64.0

    # Four blank frames at threshold=0.0 must NEVER pull the player toward (0, 0)
    for _ in range(LOST_FIX_REJECTED_FRAMES + 1):
        p_blank = service.process_frame(blank_frame)
        assert p_blank is None
        await service._handle_tick_result(p_blank)

    st_lost = service.status()
    assert st_lost.fix_lost is True
    assert st_lost.last_position is not None
    assert st_lost.last_position.stale is True
    assert st_lost.last_position.x == saved_x
    assert st_lost.last_position.y == saved_y

    # Valid frame recovers cleanly
    p_rec = service.process_frame(valid_frame)
    assert p_rec is not None
    await service._handle_tick_result(p_rec)
    st_rec = service.status()
    assert st_rec.fix_lost is False
    assert st_rec.last_position is not None
    assert st_rec.last_position.stale is False
    assert st_rec.last_position.confidence > 0.0


def test_camera_cone_mask_excludes_inner_cyan_wedge_but_preserves_outer_lake() -> None:
    canvas = np.full((256, 256, 3), (60, 110, 70), dtype=np.uint8)
    # Paint a bright cyan camera-FOV wedge to the North-East inside inner radial band (r=30..80)
    cone_pts = np.array([[128, 128], [160, 62], [194, 96]], dtype=np.int32)
    cv2.fillPoly(canvas, [cone_pts], (240, 220, 90))  # bright cyan in BGR
    # Paint a deep-teal lake in the outer ring to the South-West (r > 95)
    cv2.circle(canvas, (52, 200), 22, (130, 105, 45), -1)

    cone_mask = minimap_cv._build_camera_cone_mask(canvas)
    # Inner cyan cone pixel should be masked (255)
    assert cone_mask[92, 160] == 255
    # Outer lake pixel must remain unmasked (0)
    assert cone_mask[200, 52] == 0


def test_reference_map_6k_keeps_coarse_bounded_at_2k() -> None:
    dummy_6k = np.full((6144, 6144, 3), 80, dtype=np.uint8)
    ref = ReferenceMap.from_bgr(
        dummy_6k,
        max_dim=6144,
        minimap_world_span=112.0,
        coarse_scale=2048.0 / 6144.0,
    )
    assert ref.width == 6144
    assert ref.height == 6144
    assert 2040 <= ref.coarse_bgr.shape[1] <= 2056
    assert 2040 <= ref.coarse_bgr.shape[0] <= 2056
