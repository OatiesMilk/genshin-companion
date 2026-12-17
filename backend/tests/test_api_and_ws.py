from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app


def test_health_and_notes_endpoints(client: TestClient) -> None:
    health_res = client.get("/api/health")
    assert health_res.status_code == 200
    assert health_res.json() == {
        "status": "ok",
        "mock_mode": True,
        "active_modules": ["notes", "planner", "timers"],
    }

    notes_res = client.get("/api/notes")
    assert notes_res.status_code == 200
    payload = notes_res.json()
    assert payload["is_mock"] is True
    assert payload["stale"] is False
    assert payload["max_resin"] == 200
    assert len(payload["expeditions"]) >= 2

    refresh_res = client.get("/api/notes?refresh=true")
    assert refresh_res.status_code == 200
    assert refresh_res.json()["is_mock"] is True


def test_planner_catalog_today_and_goals_crud(client: TestClient) -> None:
    catalog_res = client.get("/api/planner/catalog")
    assert catalog_res.status_code == 200
    catalog = catalog_res.json()
    assert len(catalog["characters"]) >= 14
    assert len(catalog["weapons"]) >= 12
    assert len(catalog["domains"]) >= 36

    today_res = client.get("/api/planner/today")
    assert today_res.status_code == 200
    today = today_res.json()
    assert today["server_timezone"] == "UTC+8"
    assert today["active_goals"] == []
    assert len(today["open_domains"]) >= 12

    # Create 3 goals to verify ordering: completed ASC, priority DESC, id ASC
    g1 = client.post(
        "/api/planner/goals",
        json={
            "goal_type": "character",
            "target_name": "Bennett",
            "material_name": "Philosophies of Resistance",
            "domain_name": "Forsaken Rift",
            "open_days": ["Tuesday", "Friday", "Sunday"],
            "target_count": 12,
            "priority": 2,
        },
    )
    assert g1.status_code == 201
    g1_id = g1.json()["id"]

    g2 = client.post(
        "/api/planner/goals",
        json={
            "goal_type": "weapon",
            "target_name": "Mistsplitter Reforged",
            "material_name": "Coral Branch of a Distant Sea",
            "domain_name": "Court of Flowing Sand",
            "open_days": ["Monday", "Thursday", "Sunday"],
            "target_count": 6,
            "priority": 5,
            "notes": "For Ayaka",
        },
    )
    assert g2.status_code == 201
    g2_id = g2.json()["id"]

    g3 = client.post(
        "/api/planner/goals",
        json={
            "goal_type": "character",
            "target_name": "Furina",
            "material_name": "Philosophies of Justice",
            "domain_name": "Pale Forgotten Glory",
            "open_days": ["Tuesday", "Friday", "Sunday"],
            "target_count": 10,
            "priority": 5,
        },
    )
    assert g3.status_code == 201
    g3_id = g3.json()["id"]

    # Priority 5 goals come first ordered by id ASC (g2, g3), then g1
    goals_res = client.get("/api/planner/goals")
    assert goals_res.status_code == 200
    ids = [g["id"] for g in goals_res.json()]
    assert ids == [g2_id, g3_id, g1_id]

    # Mark g2 completed -> g2 moves to bottom; active_goals excludes g2
    patch_res = client.patch(
        f"/api/planner/goals/{g2_id}",
        json={"current_count": 6, "completed": True},
    )
    assert patch_res.status_code == 200
    assert patch_res.json()["completed"] is True
    assert patch_res.json()["current_count"] == 6

    all_after = client.get("/api/planner/goals").json()
    assert [g["id"] for g in all_after] == [g3_id, g1_id, g2_id]

    active_only = client.get("/api/planner/goals?completed=false").json()
    assert [g["id"] for g in active_only] == [g3_id, g1_id]

    today_after = client.get("/api/planner/today").json()
    assert [g["id"] for g in today_after["active_goals"]] == [g3_id, g1_id]

    # Delete & 404 checks
    assert client.delete(f"/api/planner/goals/{g1_id}").status_code == 204
    assert client.delete(f"/api/planner/goals/{g1_id}").status_code == 404
    assert client.patch("/api/planner/goals/999999", json={"priority": 3}).status_code == 404

    # Validation checks
    bad_goal = client.post(
        "/api/planner/goals",
        json={
            "goal_type": "character",
            "target_name": "   ",
            "material_name": "Ballad",
            "domain_name": "Forsaken Rift",
            "open_days": [],
        },
    )
    assert bad_goal.status_code == 422


def test_timers_presets_and_crud(client: TestClient) -> None:
    presets_res = client.get("/api/timers/presets")
    assert presets_res.status_code == 200
    presets = presets_res.json()
    assert len(presets) >= 12

    # local_specialty defaults to 172800s
    t1 = client.post(
        "/api/timers",
        json={"label": "Lumitoile", "category": "local_specialty"},
    )
    assert t1.status_code == 201
    assert t1.json()["duration_seconds"] == 172800

    # world_boss defaults to 180s
    t2 = client.post(
        "/api/timers",
        json={"label": "Pyro Regisvine", "category": "world_boss"},
    )
    assert t2.status_code == 201
    assert t2.json()["duration_seconds"] == 180

    # custom without duration_seconds -> 422
    bad = client.post(
        "/api/timers",
        json={"label": "Missing Duration", "category": "custom"},
    )
    assert bad.status_code == 422

    # custom with duration -> 201
    t3 = client.post(
        "/api/timers",
        json={"label": "Artifact Route", "category": "custom", "duration_seconds": 86400},
    )
    assert t3.status_code == 201

    # Ordered by expires_at ASC, id ASC -> t2 (180s), t3 (86400s), t1 (172800s)
    listed = client.get("/api/timers")
    assert listed.status_code == 200
    assert [t["id"] for t in listed.json()] == [t2.json()["id"], t3.json()["id"], t1.json()["id"]]

    assert client.delete(f"/api/timers/{t2.json()['id']}").status_code == 204
    assert client.delete(f"/api/timers/{t2.json()['id']}").status_code == 404


def test_websocket_initial_ping_refresh_and_periodic_broadcast(tmp_path: Path) -> None:
    settings = Settings(
        MOCK_MODE=True,
        DATABASE_PATH=str(tmp_path / "ws_test.db"),
    )
    app = create_app(settings, ws_interval_seconds=0.05)

    with TestClient(
        app,
        base_url="http://127.0.0.1:8000",
        headers={"X-Genshin-Companion-Action": "api"},
    ) as tc, tc.websocket_connect("ws://127.0.0.1:8000/ws") as ws:
        initial = ws.receive_json()
        assert initial["type"] == "notes_update"
        assert initial["payload"]["is_mock"] is True

        ws.send_text("ping")
        assert ws.receive_json() == {"type": "pong"}

        ws.send_json({"type": "ping"})
        assert ws.receive_json() == {"type": "pong"}

        # Trigger manual refresh broadcast
        res = tc.get("/api/notes?refresh=true")
        assert res.status_code == 200
        broadcast = ws.receive_json()
        assert broadcast["type"] == "notes_update"

        # Periodic loop pushes another notes_update
        periodic = ws.receive_json()
        assert periodic["type"] == "notes_update"


def test_websocket_resilience_when_live_cookies_missing(tmp_path: Path) -> None:
    settings = Settings(
        MOCK_MODE=False,
        DATABASE_PATH=str(tmp_path / "ws_err_test.db"),
    )
    app = create_app(settings, ws_interval_seconds=0.05)

    with TestClient(
        app,
        base_url="http://127.0.0.1:8000",
        headers={"X-Genshin-Companion-Action": "api"},
    ) as tc:
        http_res = tc.get("/api/notes")
        assert http_res.status_code == 503
        assert "HoYoLAB cookies are not configured" in http_res.json()["detail"]

        with tc.websocket_connect("ws://127.0.0.1:8000/ws") as ws:
            err_msg = ws.receive_json()
            assert err_msg["type"] == "error"
            assert "HoYoLAB cookies are not configured" in err_msg["payload"]["detail"]

            # Client remains connected and responsive
            ws.send_text("ping")
            assert ws.receive_json() == {"type": "pong"}
