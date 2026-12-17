from __future__ import annotations

import time
from pathlib import Path

import numpy as np
import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from app.config import Settings
from app.main import create_app
from app.routers.ws import WebSocketHub
from app.services import minimap_cv
from app.services.minimap_cv import MinimapTrackerService, ReferenceMap

EXPECTED_PIN_KEYS = {
    "id",
    "title",
    "category",
    "region",
    "x",
    "y",
    "notes",
    "collected",
    "is_custom",
    "route_order",
    "created_at",
    "updated_at",
}


def test_m3_pin_lifecycle_combined_filters_and_route_order(tmp_path: Path) -> None:
    settings = Settings(
        MOCK_MODE=True,
        DATABASE_PATH=str(tmp_path / "m3_pins_acceptance.db"),
    )
    app = create_app(settings, ws_interval_seconds=60.0)

    with TestClient(
        app,
        base_url="http://127.0.0.1:8000",
        headers={"X-Genshin-Companion-Action": "api"},
    ) as tc:
        # 1. Create custom and non-custom pins spanning categories & regions
        p1_res = tc.post(
            "/api/map/pins",
            json={
                "title": "Stormterror Lair Chest",
                "category": "chest",
                "region": "Mondstadt",
                "x": -1200.5,
                "y": 2450.25,
                "notes": "Top of tower",
                "collected": False,
                "is_custom": True,
                "route_order": 2,
            },
        )
        assert p1_res.status_code == 201
        p1 = p1_res.json()
        assert set(p1.keys()) == EXPECTED_PIN_KEYS
        assert p1["route_order"] == 2
        assert p1["collected"] is False

        p2_res = tc.post(
            "/api/map/pins",
            json={
                "title": "Guyun Stone Forest Domain",
                "category": "domain",
                "region": "Liyue",
                "x": 1650.0,
                "y": -1150.0,
                "collected": True,
                "is_custom": True,
                "route_order": 1,
            },
        )
        assert p2_res.status_code == 201
        p2 = p2_res.json()

        # Boundary world coordinates [-4096, 4096] are valid
        boundary_res = tc.post(
            "/api/map/pins",
            json={
                "title": "World Edge Marker",
                "category": "custom",
                "region": "Natlan",
                "x": -4096.0,
                "y": 4096.0,
            },
        )
        assert boundary_res.status_code == 201
        boundary_pin = boundary_res.json()
        assert boundary_pin["x"] == -4096.0
        assert boundary_pin["y"] == 4096.0

        # Out-of-bounds coordinates and invalid route_order rejected with 422
        assert (
            tc.post(
                "/api/map/pins",
                json={"title": "Too far east", "x": 4096.01, "y": 0.0},
            ).status_code
            == 422
        )
        assert (
            tc.post(
                "/api/map/pins",
                json={"title": "Bad route order", "x": 0.0, "y": 0.0, "route_order": 0},
            ).status_code
            == 422
        )
        assert (
            tc.post(
                "/api/map/pins",
                json={"title": "Bad route order hi", "x": 0.0, "y": 0.0, "route_order": 1000},
            ).status_code
            == 422
        )

        # 2. Combined query filters: category + collected + region (case-insensitive)
        filtered = tc.get(
            "/api/map/pins",
            params={"category": "chest", "collected": "false", "region": "mondstadt"},
        )
        assert filtered.status_code == 200
        filtered_ids = {item["id"] for item in filtered.json()}
        assert p1["id"] in filtered_ids
        assert p2["id"] not in filtered_ids
        assert all(
            item["category"] == "chest"
            and item["collected"] is False
            and item["region"].lower() == "mondstadt"
            for item in filtered.json()
        )

        # 3. PATCH update: set and clear route_order, toggle collected, reject explicit nulls
        patch_set = tc.patch(
            f"/api/map/pins/{boundary_pin['id']}",
            json={"collected": True, "route_order": 7, "notes": "Verified corner"},
        )
        assert patch_set.status_code == 200
        assert patch_set.json()["collected"] is True
        assert patch_set.json()["route_order"] == 7
        assert patch_set.json()["notes"] == "Verified corner"

        patch_clear = tc.patch(
            f"/api/map/pins/{boundary_pin['id']}",
            json={"route_order": None},
        )
        assert patch_clear.status_code == 200
        assert patch_clear.json()["route_order"] is None
        assert patch_clear.json()["collected"] is True

        for non_nullable in ("title", "category", "region", "x", "y", "notes", "collected"):
            bad = tc.patch(
                f"/api/map/pins/{boundary_pin['id']}",
                json={non_nullable: None},
            )
            assert bad.status_code == 422, f"{non_nullable}=null must fail with 422"

        # 4. Delete lifecycle & 404 after deletion
        del_res = tc.delete(f"/api/map/pins/{p1['id']}")
        assert del_res.status_code == 204
        assert tc.delete(f"/api/map/pins/{p1['id']}").status_code == 404

        remaining_ids = {item["id"] for item in tc.get("/api/map/pins").json()}
        assert p1["id"] not in remaining_ids
        assert p2["id"] in remaining_ids
        assert boundary_pin["id"] in remaining_ids


def test_m3_tracker_origin_guard_ws_contract_and_m1_m2_coexistence(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def _fail_if_mss_called() -> object:
        raise AssertionError("mss must not be invoked in mock mode or on 403 origin rejection")

    monkeypatch.setattr(minimap_cv.mss, "mss", _fail_if_mss_called)

    settings = Settings(
        MOCK_MODE=True,
        DATABASE_PATH=str(tmp_path / "m3_ws_acceptance.db"),
        MAP_TRACKER_HZ=8.0,
        MAP_CONFIDENCE_THRESHOLD=0.55,
    )
    app = create_app(settings, ws_interval_seconds=60.0)

    with TestClient(
        app,
        base_url="http://127.0.0.1:8000",
        headers={"X-Genshin-Companion-Action": "api"},
    ) as tc:
        # Untrusted Origin / cross-site Sec-Fetch-Site rejected on start & stop
        for endpoint in ("/api/map/tracker/start", "/api/map/tracker/stop"):
            assert (
                tc.post(endpoint, headers={"Origin": "https://attacker.invalid"}).status_code
                == 403
            )
            assert tc.post(endpoint, headers={"Origin": ""}).status_code == 403
            assert (
                tc.post(endpoint, headers={"Sec-Fetch-Site": "cross-site"}).status_code
                == 403
            )

        status_before = tc.get("/api/map/tracker/status").json()
        assert status_before["running"] is False
        assert status_before["mode"] == "mock"
        assert status_before["last_position"] is None

        # Untrusted WebSocket origin rejected
        with (
            pytest.raises((WebSocketDisconnect, Exception)),
            tc.websocket_connect("ws://127.0.0.1:8000/ws", headers={"Origin": "https://attacker.invalid"}),
        ):
            pass

        # Trusted WS preserves M1/M2 first-frame contract (no unsolicited tracker frames)
        with tc.websocket_connect(
            "ws://127.0.0.1:8000/ws",
            headers={"Origin": "http://127.0.0.1:5173"},
        ) as ws:
            first = ws.receive_json()
            assert first["type"] == "notes_update"
            assert first["payload"]["is_mock"] is True

            # Start tracker with empty body and trusted Sec-Fetch-Site / Origin
            start_res = tc.post(
                "/api/map/tracker/start",
                headers={
                    "Origin": "http://127.0.0.1:5173",
                    "Sec-Fetch-Site": "same-origin",
                    "X-Genshin-Companion-Action": "api",
                },
            )
            assert start_res.status_code == 200
            start_body = start_res.json()
            assert start_body["running"] is True
            assert start_body["mode"] == "mock"
            assert 5.0 <= start_body["hz"] <= 10.0

            # M1/M2 health & planner endpoints remain completely intact while tracker streams
            assert tc.get("/api/health").json() == {
                "status": "ok",
                "mock_mode": True,
                "active_modules": ["notes", "planner", "timers"],
            }
            assert tc.get("/api/planner/today").status_code == 200

            # Collect streamed player_position frames and verify ping/pong works concurrently
            saw_start_status = False
            positions: list[dict] = []
            timestamps: list[float] = []

            for _ in range(12):
                msg = ws.receive_json()
                if msg["type"] == "tracker_status" and msg["payload"]["running"] is True:
                    saw_start_status = True
                elif msg["type"] == "player_position":
                    payload = msg["payload"]
                    assert set(payload.keys()) == {
                        "x",
                        "y",
                        "angle",
                        "confidence",
                        "region",
                        "stale",
                        "is_underground",
                        "active_floor_id",
                        "active_floor_name",
                    }
                    assert -4096.0 <= payload["x"] <= 4096.0
                    assert -4096.0 <= payload["y"] <= 4096.0
                    assert 0.0 <= payload["angle"] < 360.0
                    assert payload["confidence"] >= 0.55
                    assert payload["region"] == "teyvat"
                    positions.append(payload)
                    timestamps.append(time.monotonic())
                if len(positions) >= 4:
                    break

            assert saw_start_status is True
            assert len(positions) >= 4

            # Ping/pong continues working while player_position frames stream
            ws.send_json({"type": "ping"})
            saw_pong = False
            for _ in range(10):
                msg = ws.receive_json()
                if msg == {"type": "pong"}:
                    saw_pong = True
                    break
            assert saw_pong is True

            # Status endpoint reflects latest position
            mid_status = tc.get("/api/map/tracker/status").json()
            assert mid_status["running"] is True
            assert mid_status["last_position"] is not None

            # Stop tracker and verify tracker_status running=False broadcast
            stop_res = tc.post(
                "/api/map/tracker/stop",
                headers={
                    "Origin": "http://127.0.0.1:5173",
                    "X-Genshin-Companion-Action": "api",
                },
            )
            assert stop_res.status_code == 200
            assert stop_res.json()["running"] is False

            saw_stop_status = False
            for _ in range(10):
                msg = ws.receive_json()
                if msg["type"] == "tracker_status" and msg["payload"]["running"] is False:
                    saw_stop_status = True
                    break
            assert saw_stop_status is True


def test_m3_cv_service_process_frame_accepts_textured_and_rejects_occluded(
    tmp_path: Path,
) -> None:
    atlas = ReferenceMap.build_synthetic_atlas(1024)
    settings = Settings(
        MOCK_MODE=True,
        DATABASE_PATH=str(tmp_path / "m3_cv_accept.db"),
        MAP_CONFIDENCE_THRESHOLD=0.55,
    )
    service = MinimapTrackerService(settings, WebSocketHub(), reference_map=atlas)

    valid_frame = atlas.render_synthetic_frame(
        -880.0,
        640.0,
        135.0,
        resolution=(2560, 1440),
    )
    pos = service.process_frame(valid_frame)
    assert pos is not None
    assert abs(pos.x - (-880.0)) <= 40.0
    assert abs(pos.y - 640.0) <= 40.0
    assert pos.confidence >= 0.55
    assert 0.0 <= pos.angle < 360.0

    # Blank/occluded frame must be suppressed without clobbering smoother state
    occluded = np.zeros((1440, 2560, 3), dtype=np.uint8)
    assert service.process_frame(occluded) is None
    assert service.smoother.current == pos
