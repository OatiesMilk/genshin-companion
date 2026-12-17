from __future__ import annotations

import math
import statistics
import time
from pathlib import Path
from unittest.mock import patch

import cv2
import genshin
import numpy as np
import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app
from app.services import minimap_cv
from app.services.hoyolab import HoyolabService
from app.services.minimap_cv import (
    PositionSmoother,
    ReferenceMap,
    clamp_world_coords,
    crop_minimap_from_frame,
    estimate_player_angle,
    match_minimap_to_world,
    normalize_angle,
)


def test_coordinate_transform_and_bounds_clamping() -> None:
    assert clamp_world_coords(-5000.0, 5000.0) == (-4096.0, 4096.0)
    assert clamp_world_coords(123.4, -567.8) == (123.4, -567.8)
    assert normalize_angle(360.0) == 0.0
    assert normalize_angle(-45.0) == 315.0

    atlas = ReferenceMap.build_synthetic_atlas(512)
    assert atlas.width == 512
    assert atlas.height == 512

    for wx, wy in [(0.0, 0.0), (920.0, 1180.0), (-2400.0, -1500.0), (4096.0, -4096.0)]:
        px, py = atlas.world_to_atlas_px(wx, wy)
        rx, ry = atlas.atlas_px_to_world(px, py)
        assert rx == pytest.approx(wx, abs=1e-4)
        assert ry == pytest.approx(wy, abs=1e-4)


@pytest.mark.parametrize(
    "resolution",
    [(1920, 1080), (2560, 1440), (3840, 2160)],
)
@pytest.mark.parametrize(
    ("target_x", "target_y", "target_angle"),
    [
        (920.0, 1180.0, 0.0),
        (-1320.0, 1740.0, 90.0),
        (1540.0, -1280.0, 215.0),
        (-2140.0, 140.0, 315.0),
    ],
)
def test_opencv_match_and_angle_on_16_9_frames(
    resolution: tuple[int, int],
    target_x: float,
    target_y: float,
    target_angle: float,
) -> None:
    atlas = ReferenceMap.build_synthetic_atlas(1024)
    frame = atlas.render_synthetic_frame(
        target_x,
        target_y,
        target_angle,
        resolution=resolution,
    )
    minimap = crop_minimap_from_frame(frame)
    assert minimap.shape == (256, 256, 3)

    mx, my, conf = match_minimap_to_world(minimap, atlas)
    assert conf >= 0.80
    assert abs(mx - target_x) <= 32.0
    assert abs(my - target_y) <= 32.0

    est_angle = estimate_player_angle(minimap)
    angle_diff = abs(((est_angle - target_angle + 540.0) % 360.0) - 180.0)
    assert angle_diff <= 15.0


def test_opencv_square_patch_blank_rejection_and_latency(tmp_path: Path) -> None:
    atlas = ReferenceMap.build_synthetic_atlas(1024)

    # Square patch direct passthrough
    patch = atlas.render_synthetic_minimap_patch(520.0, -960.0, 45.0)
    cropped = crop_minimap_from_frame(patch)
    mx, my, conf = match_minimap_to_world(cropped, atlas)
    assert conf >= 0.80
    assert abs(mx - 520.0) <= 32.0
    assert abs(my - (-960.0)) <= 32.0

    # Flat/blank frame rejected with low confidence
    blank = np.full((1080, 1920, 3), (30, 30, 30), dtype=np.uint8)
    blank_crop = crop_minimap_from_frame(blank)
    _, _, blank_conf = match_minimap_to_world(blank_crop, atlas)
    assert blank_conf < 0.25

    # Benchmark process_frame latency (< 100ms median/frame offline)
    from app.routers.ws import WebSocketHub
    from app.services.minimap_cv import MinimapTrackerService

    settings = Settings(MOCK_MODE=True, DATABASE_PATH=str(tmp_path / "bench.db"))
    service = MinimapTrackerService(settings, WebSocketHub(), reference_map=atlas)
    frame = atlas.render_synthetic_frame(920.0, 1180.0, 60.0, resolution=(1920, 1080))

    # Warm initial calls (cold coarse search + JIT/cache stabilization)
    for _ in range(2):
        pos_warm = service.process_frame(frame)
        assert pos_warm is not None

    # Measure 10 consecutive tracking frames
    frame_times_ms: list[float] = []
    for _ in range(10):
        t0 = time.perf_counter()
        pos = service.process_frame(frame)
        frame_times_ms.append((time.perf_counter() - t0) * 1000.0)
        assert pos is not None
    median_ms = statistics.median(frame_times_ms)
    assert median_ms < 100.0, f"Expected median < 100ms/frame, got {median_ms:.2f}ms"


def test_position_smoother_ema_wraparound_teleport_and_suppression() -> None:
    smoother = PositionSmoother(alpha=0.5, confidence_threshold=0.55)

    # Low confidence before any state -> None
    assert smoother.update(100.0, 200.0, 10.0, 0.30) is None
    assert smoother.current is None

    # Initial valid fix
    p1 = smoother.update(100.0, 200.0, 359.0, 0.90)
    assert p1 is not None
    assert p1.x == 100.0
    assert p1.y == 200.0
    assert p1.angle == 359.0

    # Angle wraparound 359 -> 1 should pass smoothly through 0 (shortest arc +2 deg * 0.5 = 0.0)
    p2 = smoother.update(110.0, 210.0, 1.0, 0.90)
    assert p2 is not None
    assert p2.x == pytest.approx(105.0, abs=0.01)
    assert p2.y == pytest.approx(205.0, abs=0.01)
    assert p2.angle == pytest.approx(0.0, abs=0.1) or p2.angle >= 359.9

    # Low confidence frame suppressed without mutating smoothed state
    assert smoother.update(900.0, 900.0, 180.0, 0.40) is None
    assert smoother.current == p2

    # Teleport snap when distance > 600 and confidence >= 0.75
    p3 = smoother.update(2000.0, -1500.0, 135.0, 0.88)
    assert p3 is not None
    assert p3.x == 2000.0
    assert p3.y == -1500.0
    assert p3.angle == 135.0


def test_tracker_origin_guard_idempotency_and_mock_ws_stream(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    mss_called = False

    def _fail_if_mss_called() -> object:
        nonlocal mss_called
        mss_called = True
        raise AssertionError("mss should not be invoked on rejected or mock requests")

    monkeypatch.setattr(minimap_cv.mss, "mss", _fail_if_mss_called)

    settings = Settings(
        MOCK_MODE=True,
        DATABASE_PATH=str(tmp_path / "tracker_mock.db"),
        MAP_TRACKER_HZ=8.0,
    )
    app = create_app(settings, ws_interval_seconds=60.0)

    with TestClient(
        app,
        base_url="http://127.0.0.1:8000",
        headers={"X-Genshin-Companion-Action": "api"},
    ) as tc:
        # Health check M1/M2 compatibility intact
        assert tc.get("/api/health").json() == {
            "status": "ok",
            "mock_mode": True,
            "active_modules": ["notes", "planner", "timers"],
        }

        # Untrusted Origin rejected with 403 before touching state or mss
        assert (
            tc.post(
                "/api/map/tracker/start",
                headers={"Origin": "https://evil.example.com"},
            ).status_code
            == 403
        )
        assert (
            tc.post(
                "/api/map/tracker/stop",
                headers={"Origin": "https://evil.example.com"},
            ).status_code
            == 403
        )
        assert (
            tc.post(
                "/api/map/tracker/start",
                headers={"Sec-Fetch-Site": "cross-site"},
            ).status_code
            == 403
        )
        assert (
            tc.post(
                "/api/map/tracker/stop",
                headers={"Sec-Fetch-Site": "cross-site"},
            ).status_code
            == 403
        )
        assert mss_called is False

        with tc.websocket_connect("ws://127.0.0.1:8000/ws") as ws:
            # First WS frame MUST remain notes_update; ping->pong immediate
            first_frame = ws.receive_json()
            assert first_frame["type"] == "notes_update"
            ws.send_text("ping")
            assert ws.receive_json() == {"type": "pong"}

            # Start tracker with trusted Origin
            start_res = tc.post(
                "/api/map/tracker/start",
                headers={"Origin": "http://localhost:5173"},
                json={"region": "teyvat"},
            )
            assert start_res.status_code == 200
            start_data = start_res.json()
            assert start_data["running"] is True
            assert start_data["mode"] == "mock"
            assert start_data["hz"] == 8.0
            assert start_data["last_error"] is None

            # Idempotent start returns 200 without duplicating loop
            start_again = tc.post("/api/map/tracker/start")
            assert start_again.status_code == 200
            assert start_again.json()["running"] is True

            # Receive tracker_status + multiple player_position frames at ~8Hz
            seen_types: list[str] = []
            positions: list[dict] = []
            for _ in range(10):
                msg = ws.receive_json()
                seen_types.append(msg["type"])
                if msg["type"] == "player_position":
                    positions.append(msg["payload"])
                    assert -4096.0 <= msg["payload"]["x"] <= 4096.0
                    assert -4096.0 <= msg["payload"]["y"] <= 4096.0
                    assert 0.0 <= msg["payload"]["angle"] < 360.0
                    assert msg["payload"]["confidence"] >= 0.55
                    assert msg["payload"]["region"] == "teyvat"
                if len(positions) >= 3:
                    break

            assert "tracker_status" in seen_types
            assert len(positions) >= 3

            # Stop tracker cleanly & verify tracker_status broadcast
            stop_res = tc.post(
                "/api/map/tracker/stop",
                headers={"Origin": "http://localhost:5173"},
            )
            assert stop_res.status_code == 200
            assert stop_res.json()["running"] is False

            # Idempotent stop
            stop_again = tc.post("/api/map/tracker/stop")
            assert stop_again.status_code == 200
            assert stop_again.json()["running"] is False


def test_live_mode_missing_monitors_503_and_midrun_capture_error_clean_stop(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    atlas = ReferenceMap.build_synthetic_atlas(1024)
    sample_bgr = atlas.render_synthetic_frame(920.0, 1180.0, 45.0, resolution=(1920, 1080))
    h, w, _ = sample_bgr.shape
    sample_bgra = np.empty((h, w, 4), dtype=np.uint8)
    sample_bgra[:, :, :3] = sample_bgr
    sample_bgra[:, :, 3] = 255

    # 1. Missing monitors on /start -> 503, running=False, last_error set
    class _EmptyMonitorsMSS:
        def __init__(self) -> None:
            self.monitors: list[dict] = []

        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc, tb):
            return False

    monkeypatch.setattr(minimap_cv.mss, "mss", _EmptyMonitorsMSS)
    monkeypatch.setenv("HOYOLAB_LTUID", "999999")
    monkeypatch.setenv("HOYOLAB_LTOKEN", "synthetic_live_test_token")

    ref_img_path = tmp_path / "teyvat_ref.png"
    cv2.imwrite(str(ref_img_path), atlas.atlas_bgr)

    settings = Settings(
        _env_file=None,
        MOCK_MODE=False,
        DATABASE_PATH=str(tmp_path / "tracker_live_err.db"),
        MAP_TRACKER_HZ=8.0,
        MAP_REFERENCE_PATH=str(ref_img_path),
    )
    offline_notes = HoyolabService(Settings(_env_file=None, MOCK_MODE=True))
    app = create_app(settings, hoyolab_service=offline_notes, ws_interval_seconds=60.0)

    with (
        patch.object(
            genshin,
            "Client",
            side_effect=AssertionError("genshin.Client must never be called in offline test"),
        ) as mock_hoyolab_client,
        TestClient(
            app,
            base_url="http://127.0.0.1:8000",
            headers={"X-Genshin-Companion-Action": "api"},
        ) as tc,
    ):
        fail_res = tc.post("/api/map/tracker/start")
        assert fail_res.status_code == 503
        status_after_fail = tc.get("/api/map/tracker/status").json()
        assert status_after_fail["running"] is False
        assert status_after_fail["mode"] == "live"
        assert status_after_fail["last_error"] is not None

        # 2. Succeed on start, then fail mid-run -> single tracker_status broadcast + clean stop
        grab_count = 0

        class _Shot:
            def __init__(self, arr: np.ndarray) -> None:
                self._arr = arr

            def __array__(self, dtype=None):
                return self._arr if dtype is None else self._arr.astype(dtype)

        class _FlakyMSS:
            def __init__(self) -> None:
                self.monitors = [
                    {"left": 0, "top": 0, "width": w, "height": h},
                    {"left": 0, "top": 0, "width": w, "height": h},
                ]

            def __enter__(self):
                return self

            def __exit__(self, exc_type, exc, tb):
                return False

            def grab(self, monitor: dict) -> _Shot:
                nonlocal grab_count
                grab_count += 1
                if grab_count >= 3:
                    raise RuntimeError("Display disconnected mid-run")
                return _Shot(sample_bgra)

        monkeypatch.setattr(minimap_cv.mss, "mss", _FlakyMSS)

        with tc.websocket_connect("ws://127.0.0.1:8000/ws") as ws:
            ws.receive_json()  # initial error or notes_update

            start_ok = tc.post("/api/map/tracker/start")
            assert start_ok.status_code == 200
            assert start_ok.json()["running"] is True
            assert start_ok.json()["last_error"] is None  # cleared on start!

            stopped_status_msgs: list[dict] = []
            for _ in range(15):
                msg = ws.receive_json()
                if msg["type"] == "tracker_status" and msg["payload"]["running"] is False:
                    stopped_status_msgs.append(msg["payload"])
                    break

            assert len(stopped_status_msgs) == 1
            assert "Display disconnected mid-run" in (stopped_status_msgs[0]["last_error"] or "")

            final_status = tc.get("/api/map/tracker/status").json()
            assert final_status["running"] is False
            assert "Display disconnected mid-run" in (final_status["last_error"] or "")
            assert mock_hoyolab_client.call_count == 0


def test_lifespan_shutdown_stops_running_tracker_before_db_close(tmp_path: Path) -> None:
    settings = Settings(
        MOCK_MODE=True,
        DATABASE_PATH=str(tmp_path / "shutdown_test.db"),
        MAP_TRACKER_HZ=8.0,
    )
    app = create_app(settings, ws_interval_seconds=60.0)

    with TestClient(
        app,
        base_url="http://127.0.0.1:8000",
        headers={"X-Genshin-Companion-Action": "api"},
    ) as tc:
        res = tc.post("/api/map/tracker/start")
        assert res.status_code == 200
        assert app.state.tracker_service.status().running is True

    # Exiting TestClient runs lifespan finally -> tracker must be stopped cleanly
    assert app.state.tracker_service.status().running is False
    assert app.state.db._conn is None


def test_map_pins_seed_crud_null_validation_and_restart_persistence(
    tmp_path: Path,
) -> None:
    db_path = str(tmp_path / "map_pins.db")
    settings = Settings(MOCK_MODE=True, DATABASE_PATH=db_path)

    app1 = create_app(settings)
    with TestClient(
        app1,
        base_url="http://127.0.0.1:8000",
        headers={"X-Genshin-Companion-Action": "api"},
    ) as tc1:
        # Fresh installs start pin-free (no cluttered starter pins)
        seeded_res = tc1.get("/api/map/pins")
        assert seeded_res.status_code == 200
        assert seeded_res.json() == []

        # Create two user pins (Mondstadt waypoint & Liyue boss)
        p1_res = tc1.post(
            "/api/map/pins",
            json={
                "title": "Mondstadt Gate",
                "category": "waypoint",
                "region": "Mondstadt",
                "x": 2043.9,
                "y": -25.6,
                "notes": "Main gate",
            },
        )
        assert p1_res.status_code == 201
        first_pin = p1_res.json()

        p2_res = tc1.post(
            "/api/map/pins",
            json={
                "title": "Geo Hypostasis",
                "category": "boss",
                "region": "Liyue",
                "x": 2036.5,
                "y": -797.2,
                "notes": "Guyun Stone Forest",
            },
        )
        assert p2_res.status_code == 201
        second_pin = p2_res.json()

        # Edit and delete user pins to verify restart persists changes
        assert (
            tc1.patch(
                f"/api/map/pins/{first_pin['id']}",
                json={"collected": True, "notes": "User collected note"},
            ).status_code
            == 200
        )
        assert tc1.delete(f"/api/map/pins/{second_pin['id']}").status_code == 204
        assert tc1.delete(f"/api/map/pins/{second_pin['id']}").status_code == 404

        # Create custom pin with route_order
        create_res = tc1.post(
            "/api/map/pins",
            json={
                "title": "  My Cor Lapis Route #1  ",
                "category": "custom",
                "region": "Liyue",
                "x": 125.5,
                "y": -420.25,
                "notes": "  Climb cliff  ",
                "route_order": 1,
            },
        )
        assert create_res.status_code == 201
        created = create_res.json()
        assert created["title"] == "My Cor Lapis Route #1"
        assert created["notes"] == "Climb cliff"
        assert created["is_custom"] is True
        assert created["collected"] is False
        assert created["route_order"] == 1
        custom_id = created["id"]

        all_pins = tc1.get("/api/map/pins").json()
        assert len(all_pins) == 2

        # Query filters
        collected_only = tc1.get("/api/map/pins?collected=true").json()
        assert [p["id"] for p in collected_only] == [first_pin["id"]]
        custom_only = tc1.get("/api/map/pins?category=custom").json()
        assert [p["id"] for p in custom_only] == [custom_id]
        liyue_only = tc1.get("/api/map/pins?region=liyue").json()
        assert all(p["region"] == "Liyue" for p in liyue_only)

        # PATCH route_order: null MUST clear route_order to NULL in SQLite
        clear_route = tc1.patch(f"/api/map/pins/{custom_id}", json={"route_order": None})
        assert clear_route.status_code == 200
        assert clear_route.json()["route_order"] is None

        # PATCH explicit null on ANY non-nullable field MUST return 422
        for bad_field in ("title", "category", "region", "x", "y", "notes", "collected"):
            bad_patch = tc1.patch(f"/api/map/pins/{custom_id}", json={bad_field: None})
            assert bad_patch.status_code == 422, f"{bad_field}: null must return 422"

        # 404 & 422 checks
        assert tc1.patch("/api/map/pins/999999", json={"title": "Missing"}).status_code == 404
        assert (
            tc1.post(
                "/api/map/pins",
                json={"title": "   ", "x": 0.0, "y": 0.0},
            ).status_code
            == 422
        )
        assert (
            tc1.post(
                "/api/map/pins",
                json={"title": "Out of bounds", "x": 5000.0, "y": 0.0},
            ).status_code
            == 422
        )
        assert (
            tc1.post(
                "/api/map/pins",
                json={"title": "NaN", "x": math.nan if False else "nan", "y": 0.0},
            ).status_code
            == 422
        )

        expected_count = len(all_pins)

    # Restart app against same SQLite DB -> edits, deletions, custom pin, and NULL route persist
    app2 = create_app(settings)
    with TestClient(
        app2,
        base_url="http://127.0.0.1:8000",
        headers={"X-Genshin-Companion-Action": "api"},
    ) as tc2:
        reloaded = tc2.get("/api/map/pins").json()
        assert len(reloaded) == expected_count
        by_id = {p["id"]: p for p in reloaded}
        assert second_pin["id"] not in by_id
        assert by_id[first_pin["id"]]["collected"] is True
        assert by_id[first_pin["id"]]["notes"] == "User collected note"
        assert by_id[custom_id]["route_order"] is None


def test_legacy_starter_pins_cleaned_once_while_preserving_custom_pins(
    tmp_path: Path,
) -> None:
    """Upgrading from v0.4.0 cleans legacy is_custom=0 starter pins while keeping user pins."""
    import asyncio

    from app.db import Database

    db_path = str(tmp_path / "upgrade_pins.db")

    async def _seed_legacy_db() -> None:
        db = Database(db_path)
        await db.connect()
        try:
            conn = db.connection
            await conn.executemany(
                """
                INSERT INTO map_pins (
                    title, category, region, x, y, notes,
                    collected, is_custom, route_order, created_at, updated_at
                )
                VALUES (
                    ?, ?, ?, ?, ?, ?, 0, ?, NULL,
                    '2026-12-16T00:00:00Z', '2026-12-16T00:00:00Z'
                )
                """,
                [
                    ("Legacy Starter 1", "waypoint", "Mondstadt", 100.0, 200.0, "", 0),
                    ("Legacy Starter 2", "oculus", "Liyue", 300.0, 400.0, "", 0),
                    ("My Keep Pin", "custom", "Fontaine", 150.0, 250.0, "Keep me", 1),
                ],
            )
            await conn.execute(
                "INSERT OR REPLACE INTO app_meta (key, value) VALUES ('map_pins_seeded_v1', '1')"
            )
            await conn.commit()
        finally:
            await db.close()

    asyncio.run(_seed_legacy_db())

    app = create_app(Settings(MOCK_MODE=True, DATABASE_PATH=db_path))
    with TestClient(
        app,
        base_url="http://127.0.0.1:8000",
        headers={"X-Genshin-Companion-Action": "api"},
    ) as tc:
        pins = tc.get("/api/map/pins").json()
        assert [p["title"] for p in pins] == ["My Keep Pin"]
        assert pins[0]["is_custom"] is True


def test_snow_minimap_masking_scoring_and_angle_estimation() -> None:
    """Wingspan Peak regression: snowy patches keep mask, reject mismatches, & keep heading."""
    rng = np.random.default_rng(20261217)

    # 1. Uniform cyan-blue snow (H=100, S=95, V=220) without a localized FOV cone
    snow_uniform = np.full((256, 256, 3), (220, 193, 138), dtype=np.uint8)
    noise = rng.integers(-6, 7, size=(256, 256, 3), dtype=np.int16)
    snow_uniform = np.clip(snow_uniform.astype(np.int16) + noise, 0, 255).astype(np.uint8)
    assert int(np.count_nonzero(minimap_cv._build_camera_cone_mask(snow_uniform))) == 0

    # Real localized cyan FOV cone still gets detected cleanly
    cone_patch = np.full((256, 256, 3), (75, 115, 70), dtype=np.uint8)
    cone_pts = np.array([[128, 128], [160, 62], [194, 96]], dtype=np.int32)
    cv2.fillPoly(cone_patch, [cone_pts], (240, 220, 90))
    assert int(np.count_nonzero(minimap_cv._build_camera_cone_mask(cone_patch))) > 100

    # 2. Bright white-blue snow preserves > 80% of base terrain mask (no snow-peak erasure)
    base_mask = minimap_cv.build_minimap_terrain_mask(256)
    snow_scene = np.full((256, 256, 3), (242, 232, 215), dtype=np.uint8)
    cv2.line(snow_scene, (20, 50), (230, 200), (175, 150, 120), thickness=8)
    cv2.rectangle(snow_scene, (40, 140), (110, 220), (215, 195, 165), thickness=-1)
    icon_free = minimap_cv._build_ui_icon_free_mask(snow_scene, base_mask)
    assert np.count_nonzero(icon_free) >= 0.80 * np.count_nonzero(base_mask)

    # 3. Multiplicative color-similarity scoring does not inflate unrelated bright-snow patches
    tpl_a = np.full((64, 64, 3), (240, 226, 208), dtype=np.uint8)
    cv2.line(tpl_a, (6, 12), (56, 52), (165, 142, 118), thickness=5)
    cv2.circle(tpl_a, (44, 18), 9, (190, 168, 138), thickness=-1)

    search_b = np.full((96, 96, 3), (238, 224, 206), dtype=np.uint8)
    cv2.line(search_b, (78, 10), (18, 82), (162, 140, 115), thickness=5)
    cv2.rectangle(search_b, (12, 12), (34, 34), (195, 175, 145), thickness=-1)

    mask_64 = cv2.resize(base_mask, (64, 64), interpolation=cv2.INTER_NEAREST)
    mismatch_score, _, _ = minimap_cv._run_masked_template_match(
        search_b, tpl_a, mask_64, use_color_similarity=True
    )
    assert mismatch_score < 0.45

    search_match = np.full((96, 96, 3), (240, 226, 208), dtype=np.uint8)
    search_match[16:80, 16:80] = tpl_a
    true_score, _, _ = minimap_cv._run_masked_template_match(
        search_match, tpl_a, mask_64, use_color_similarity=True
    )
    assert true_score >= 0.85

    # 4. Player heading arrow remains readable over bright snow (BGR=(242, 232, 215))
    bright_snow_mm = np.full((256, 256, 3), (242, 232, 215), dtype=np.uint8)
    rad = math.radians(45.0)
    fx, fy = math.sin(rad), -math.cos(rad)
    rx, ry = math.cos(rad), math.sin(rad)
    c = 128
    arrow_poly = np.array(
        [
            [int(round(c + fx * 15)), int(round(c + fy * 15))],
            [int(round(c - fx * 10 - rx * 9)), int(round(c - fy * 10 - ry * 9))],
            [int(round(c - fx * 4)), int(round(c - fy * 4))],
            [int(round(c - fx * 10 + rx * 9)), int(round(c - fy * 10 + ry * 9))],
        ],
        dtype=np.int32,
    )
    cv2.fillPoly(bright_snow_mm, [arrow_poly], (255, 252, 248))
    est_angle = estimate_player_angle(bright_snow_mm)
    angle_diff = abs(((est_angle - 45.0 + 540.0) % 360.0) - 180.0)
    assert angle_diff <= 15.0
