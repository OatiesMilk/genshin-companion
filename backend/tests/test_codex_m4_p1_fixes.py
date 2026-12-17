"""Regression tests for all 4 Codex Milestone 4 P1 blockers."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path

import aiosqlite
from fastapi.testclient import TestClient

from app.config import Settings
from app.db import Database
from app.main import create_app
from app.schemas.planner import CharacterBuildCreate
from app.services import ascension as ascension_service
from app.services import material_spawns as spawns_service
from app.services import planner as planner_service
from app.services import timers as timers_service

# ---------------------------------------------------------------------------
# P1 #1: Undo harvest must reverse ONLY builds credited by that harvest
# ---------------------------------------------------------------------------


async def test_p1_1_uncollect_preserves_capped_and_later_created_builds() -> None:
    db = Database(":memory:")
    conn = await db.connect()
    try:
        now0 = datetime(2026, 12, 9, 10, 0, 0, tzinfo=UTC)
        overlay = await spawns_service.get_material_overlay(conn, "lakelight_lily", now=now0)
        node_id = overlay.nodes[0].node_id

        # 1) Capped build: already owns 168/168 Lakelight Lilies (Lv 1 -> 90)
        capped = await planner_service.create_build(
            conn,
            CharacterBuildCreate(
                character_key="furina",
                current_level=1,
                current_ascended=False,
                target_level=90,
                progress={"lakelight_lily": 168},
            ),
            server_day="Tuesday",
        )
        # 2) Uncapped build: owns 5/168 Lakelight Lilies
        uncapped = await planner_service.create_build(
            conn,
            CharacterBuildCreate(
                character_key="furina",
                current_level=1,
                current_ascended=False,
                target_level=90,
                progress={"lakelight_lily": 5},
            ),
            server_day="Tuesday",
        )

        # Collect node -> only uncapped build gets +1 (5 -> 6); capped build stays 168
        collect_res = await spawns_service.collect_material_node(
            conn, "lakelight_lily", node_id, now=now0
        )
        assert collect_res.updated_build_ids == [uncapped.id]

        # 3) Create a new build BETWEEN collect and undo (starts at 10/168)
        later_build = await planner_service.create_build(
            conn,
            CharacterBuildCreate(
                character_key="furina",
                current_level=1,
                current_ascended=False,
                target_level=90,
                progress={"lakelight_lily": 10},
            ),
            server_day="Tuesday",
        )

        # Undo that exact harvest -> only uncapped build decrements (6 -> 5);
        # capped build MUST remain 168 and later_build MUST remain 10.
        undo_res = await spawns_service.uncollect_material_node(
            conn, "lakelight_lily", node_id, now=now0 + timedelta(seconds=30)
        )
        assert undo_res.updated_build_ids == [uncapped.id]

        builds = {
            b.id: {m.key: m.owned for m in b.core_materials}
            for b in await planner_service.list_builds(conn, server_day="Tuesday")
        }
        assert builds[capped.id]["lakelight_lily"] == 168
        assert builds[uncapped.id]["lakelight_lily"] == 5
        assert builds[later_build.id]["lakelight_lily"] == 10
    finally:
        await db.close()


async def test_p1_1_migration_adds_credited_builds_json_column(tmp_path: Path) -> None:
    db_path = tmp_path / "legacy_m4_nodes.db"
    raw = await aiosqlite.connect(str(db_path))
    await raw.executescript(
        """
        CREATE TABLE material_node_states (
            material_key TEXT NOT NULL,
            node_id TEXT NOT NULL,
            collected_at TEXT NOT NULL,
            respawn_at TEXT NOT NULL,
            PRIMARY KEY (material_key, node_id)
        );
        """
    )
    await raw.commit()
    await raw.close()

    db = Database(str(db_path))
    conn = await db.connect()
    try:
        async with conn.execute("PRAGMA table_info(material_node_states);") as cursor:
            cols = {row[1] for row in await cursor.fetchall()}
        assert "credited_builds_json" in cols
    finally:
        await db.close()


# ---------------------------------------------------------------------------
# P1 #2: Grouped timers must reconcile on timer reads even when overlay is closed
# ---------------------------------------------------------------------------


async def test_p1_2_list_timers_reconciles_partial_expiry_without_overlay() -> None:
    db = Database(":memory:")
    conn = await db.connect()
    try:
        t0 = datetime(2026, 12, 9, 10, 0, 0, tzinfo=UTC)
        t1 = t0 + timedelta(hours=1)
        overlay = await spawns_service.get_material_overlay(conn, "lakelight_lily", now=t0)
        n1, n2 = overlay.nodes[0].node_id, overlay.nodes[1].node_id

        await spawns_service.collect_material_node(conn, "lakelight_lily", n1, now=t0)
        await spawns_service.collect_material_node(conn, "lakelight_lily", n2, now=t1)

        # Before expiry: 2 nodes, deadline at t0 + 48h
        timers_before = await timers_service.list_timers(conn, now=t1 + timedelta(minutes=5))
        lily_before = next(t for t in timers_before if t.material_key == "lakelight_lily")
        assert lily_before.harvested_count == 2
        assert lily_before.expires_at == t0 + timedelta(hours=48)

        # Advance past n1's respawn (t0 + 48h + 10s) WITHOUT opening the overlay:
        # list_timers MUST reconcile and advance to n2 (1 node, future deadline t1 + 48h)
        t_after_n1 = t0 + timedelta(hours=48, seconds=10)
        timers_after = await timers_service.list_timers(conn, now=t_after_n1)
        lily_after = next(t for t in timers_after if t.material_key == "lakelight_lily")
        assert lily_after.harvested_count == 1
        assert lily_after.started_at == t1
        assert lily_after.expires_at == t1 + timedelta(hours=48)
        assert lily_after.expires_at > t_after_n1
    finally:
        await db.close()


# ---------------------------------------------------------------------------
# P1 #3: Talent targets must include required ascension phases (80 vs 80+)
# ---------------------------------------------------------------------------


def test_p1_3_talent_target_9_at_level_80_includes_phase_6_when_unascended(
    tmp_path: Path,
) -> None:
    app = create_app(
        Settings(MOCK_MODE=True, DATABASE_PATH=str(tmp_path / "p1_3.db"))
    )
    with TestClient(
        app,
        base_url="http://127.0.0.1:8000",
        headers={"X-Genshin-Companion-Action": "api"},
    ) as client:
        # Unascended Lv 80 -> target Lv 80 + Skill 9 MUST include Phase 6 ascension
        unasc_payload = {
            "character_key": "furina",
            "current_level": 80,
            "current_ascended": False,
            "target_level": 80,
            "normal_current": 1,
            "normal_target": 1,
            "skill_current": 8,
            "skill_target": 9,
            "burst_current": 1,
            "burst_target": 1,
        }
        calc_unasc = client.post("/api/planner/calculate", json=unasc_payload)
        assert calc_unasc.status_code == 200
        core_unasc = {m["key"]: m["required"] for m in calc_unasc.json()["core_materials"]}
        assert core_unasc["lakelight_lily"] == 60
        assert core_unasc["water_that_failed_to_transcend"] == 20

        build_unasc = client.post("/api/planner/builds", json=unasc_payload)
        assert build_unasc.status_code == 201
        build_core = {m["key"]: m["required"] for m in build_unasc.json()["core_materials"]}
        assert build_core["lakelight_lily"] == 60
        assert build_core["water_that_failed_to_transcend"] == 20

        # Ascended Lv 80+ -> target Lv 80 + Skill 9 already has Phase 6 -> 0 ascension mats
        asc_payload = {**unasc_payload, "current_ascended": True}
        calc_asc = client.post("/api/planner/calculate", json=asc_payload)
        assert calc_asc.status_code == 200
        core_asc = {m["key"]: m["required"] for m in calc_asc.json()["core_materials"]}
        assert "lakelight_lily" not in core_asc
        assert "water_that_failed_to_transcend" not in core_asc


# ---------------------------------------------------------------------------
# P1 #4: Anemo Traveler step-by-step rotating talent books & separate scrolls
# ---------------------------------------------------------------------------


def test_p1_4_traveler_talent_materials_match_official_rotation_and_scrolls(
    tmp_path: Path,
) -> None:
    traveler = ascension_service.get_character_full_or_none("traveler")
    assert traveler is not None

    # 1) Single step 1 -> 2 at Lv 90: Teachings of Freedom (3) + Divining Scroll (6), NO Masks
    step_1_2 = ascension_service.compute_ascension_materials(
        traveler,
        current_level=90,
        current_ascended=True,
        target_level=90,
        normal_current=1,
        normal_target=2,
        skill_current=1,
        skill_target=1,
        burst_current=1,
        burst_target=1,
    )
    core_1_2 = {m.key: m.required for m in step_1_2.core_materials}
    extra_1_2 = {m.key: m.required for m in step_1_2.extra_materials}
    assert core_1_2["teachings_of_freedom"] == 3
    assert extra_1_2["divining_scroll"] == 6
    assert "damaged_mask" not in extra_1_2

    # 2) Multi-level preview AND saved build (Lv 1 -> 90, Normal 1 -> 10) match exactly
    app = create_app(
        Settings(MOCK_MODE=True, DATABASE_PATH=str(tmp_path / "p1_4.db"))
    )
    payload = {
        "character_key": "traveler",
        "current_level": 1,
        "current_ascended": False,
        "target_level": 90,
        "normal_current": 1,
        "normal_target": 10,
        "skill_current": 1,
        "skill_target": 1,
        "burst_current": 1,
        "burst_target": 1,
    }
    with TestClient(
        app,
        base_url="http://127.0.0.1:8000",
        headers={"X-Genshin-Companion-Action": "api"},
    ) as client:
        calc_res = client.post("/api/planner/calculate", json=payload)
        assert calc_res.status_code == 200
        build_res = client.post("/api/planner/builds", json=payload)
        assert build_res.status_code == 201

        for body in (calc_res.json(), build_res.json()):
            core = {m["key"]: m["required"] for m in body["core_materials"]}
            extra = {m["key"]: m["required"] for m in body["extra_materials"]}

            # Rotating Mondstadt books for one talent 1 -> 10
            assert core["windwheel_aster"] == 168
            assert core["teachings_of_freedom"] == 3
            assert core["guide_to_resistance"] == 2 + 9
            assert core["guide_to_ballad"] == 4
            assert core["guide_to_freedom"] == 6
            assert core["philosophies_of_ballad"] == 4 + 16
            assert core["philosophies_of_freedom"] == 6
            assert core["philosophies_of_resistance"] == 12
            assert core["dvalins_sigh"] == 6
            assert core["crown_of_insight"] == 1

            # Separate Ascension Masks vs Talent Samachurl Scrolls
            assert extra["damaged_mask"] == 18
            assert extra["stained_mask"] == 30
            assert extra["ominous_mask"] == 36
            assert extra["divining_scroll"] == 6
            assert extra["sealed_scroll"] == 22
            assert extra["forbidden_curse_scroll"] == 31


# ---------------------------------------------------------------------------
# Round 2 Finding #1: Explicit grouped timer deletion must persist across reads
# ---------------------------------------------------------------------------


async def test_r2_deleted_grouped_timer_stays_deleted_on_list_and_overlay_reads() -> None:
    db = Database(":memory:")
    conn = await db.connect()
    try:
        t0 = datetime(2026, 12, 9, 10, 0, 0, tzinfo=UTC)
        build = await planner_service.create_build(
            conn,
            CharacterBuildCreate(
                character_key="furina",
                current_level=1,
                current_ascended=False,
                target_level=90,
                progress={"lakelight_lily": 2},
            ),
            server_day="Tuesday",
        )
        overlay0 = await spawns_service.get_material_overlay(conn, "lakelight_lily", now=t0)
        n1 = overlay0.nodes[0].node_id

        # Collect lily -> creates timer and increments build progress 2 -> 3
        collect_res = await spawns_service.collect_material_node(
            conn, "lakelight_lily", n1, now=t0
        )
        assert collect_res.timer is not None
        timer_id = collect_res.timer.id

        # Explicitly delete the grouped timer
        deleted = await timers_service.delete_timer(conn, timer_id)
        assert deleted is True

        # Listing timers and refreshing the overlay MUST NOT recreate the dismissed timer,
        # while the node remains collected on cooldown and earned build progress stays at 3.
        timers_after = await timers_service.list_timers(conn, now=t0 + timedelta(seconds=5))
        assert all(t.material_key != "lakelight_lily" for t in timers_after)

        overlay_after = await spawns_service.get_material_overlay(
            conn, "lakelight_lily", now=t0 + timedelta(seconds=10)
        )
        assert overlay_after.active_timer is None
        assert overlay_after.collected_count == 1
        assert next(n for n in overlay_after.nodes if n.node_id == n1).collected is True

        builds_after = await planner_service.list_builds(conn, server_day="Tuesday")
        furina_mats = {
            m.key: m.owned
            for m in next(b for b in builds_after if b.id == build.id).core_materials
        }
        assert furina_mats["lakelight_lily"] == 3
    finally:
        await db.close()


# ---------------------------------------------------------------------------
# Round 2 Finding #2: Reject impossible target_level below talent requirement
# ---------------------------------------------------------------------------


def test_r2_rejects_talent_target_above_target_level_ascension_cap(tmp_path: Path) -> None:
    app = create_app(
        Settings(MOCK_MODE=True, DATABASE_PATH=str(tmp_path / "r2_talent_cap.db"))
    )
    with TestClient(
        app,
        base_url="http://127.0.0.1:8000",
        headers={"X-Genshin-Companion-Action": "api"},
    ) as client:
        # Lv 70+ / Skill 8 targeting Lv 70 / Skill 9 is impossible (Skill 9 requires Lv 80+)
        impossible = {
            "character_key": "furina",
            "current_level": 70,
            "current_ascended": True,
            "target_level": 70,
            "normal_current": 1,
            "normal_target": 1,
            "skill_current": 8,
            "skill_target": 9,
            "burst_current": 1,
            "burst_target": 1,
        }
        calc_res = client.post("/api/planner/calculate", json=impossible)
        assert calc_res.status_code == 422

        build_res = client.post("/api/planner/builds", json=impossible)
        assert build_res.status_code == 422

        # Create a valid Lv 70+ -> Lv 70 / Skill 8 build, then attempt PATCH to Skill 9 -> 422
        valid_res = client.post(
            "/api/planner/builds",
            json={**impossible, "skill_target": 8},
        )
        assert valid_res.status_code == 201
        build_id = valid_res.json()["id"]

        patch_res = client.patch(
            f"/api/planner/builds/{build_id}",
            json={"skill_target": 9},
        )
        assert patch_res.status_code == 422

