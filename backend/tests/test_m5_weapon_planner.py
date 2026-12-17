from __future__ import annotations

import asyncio
import json
import logging
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import aiosqlite
import genshin
import pytest
from fastapi.testclient import TestClient

from app.config import DATA_DIR, Settings
from app.db import Database
from app.main import create_app
from app.services.hoyolab import HoyolabService
from app.services.weapon_ascension import (
    WEAPON_4_EXP_CUMULATIVE,
    WEAPON_5_EXP_CUMULATIVE,
    compute_weapon_ascension_materials,
    get_weapon_full_or_none,
    load_weapons_full,
)


class FakeClock:
    def __init__(self, initial: datetime) -> None:
        self.now = initial

    def __call__(self) -> datetime:
        return self.now

    def advance(self, seconds: int) -> None:
        self.now = self.now + timedelta(seconds=seconds)


# ---------------------------------------------------------------------------
# 1. Official 4★ & 5★ Weapon Ascension, EXP & Boundary Math
# ---------------------------------------------------------------------------


def test_weapon_exp_tables_and_4star_5star_1_to_90_math() -> None:
    assert len(WEAPON_4_EXP_CUMULATIVE) == 90
    assert len(WEAPON_5_EXP_CUMULATIVE) == 90
    assert WEAPON_4_EXP_CUMULATIVE[1] == 0
    assert WEAPON_4_EXP_CUMULATIVE[90] == 6_042_650
    assert WEAPON_5_EXP_CUMULATIVE[1] == 0
    assert WEAPON_5_EXP_CUMULATIVE[90] == 9_064_450

    for lvl in range(1, 90):
        assert WEAPON_4_EXP_CUMULATIVE[lvl + 1] > WEAPON_4_EXP_CUMULATIVE[lvl]
        assert WEAPON_5_EXP_CUMULATIVE[lvl + 1] > WEAPON_5_EXP_CUMULATIVE[lvl]

    # 4★ Favonius Sword 1 -> 90
    fav = get_weapon_full_or_none("favonius_sword")
    assert fav is not None and fav.rarity == 4
    res4 = compute_weapon_ascension_materials(
        fav,
        current_level=1,
        current_ascended=False,
        target_level=90,
        target_ascended=False,
    )
    c4 = {m.key: m for m in res4.core_materials}
    e4 = {m.key: m for m in res4.extra_materials}

    assert res4.total_exp == 6_042_650
    assert res4.mystic_ores_required == 605
    assert res4.total_mora == 754_265
    # ceil((3 + 3*9 + 9*9 + 27*4) / 12) * 20 = ceil(219/12)*20 = 19*20 = 380
    assert res4.estimated_resin == 380
    assert c4["tile_of_decarabians_tower"].required == 3
    assert c4["debris_of_decarabians_city"].required == 9
    assert c4["fragment_of_decarabians_epic"].required == 9
    assert c4["scattered_piece_of_decarabians_dream"].required == 4
    assert e4["heavy_horn"].required == 15
    assert e4["black_bronze_horn"].required == 18
    assert e4["black_crystal_horn"].required == 27
    assert e4["firm_arrowhead"].required == 10
    assert e4["sharp_arrowhead"].required == 15
    assert e4["weathered_arrowhead"].required == 18
    assert e4["mystic_enhancement_ore"].required == 605
    assert e4["mora"].required == 754_265
    assert all(m.map_material_key is None for m in res4.core_materials + res4.extra_materials)

    # 5★ Staff of Homa 1 -> 90
    homa = get_weapon_full_or_none("staff_of_homa")
    assert homa is not None and homa.rarity == 5
    res5 = compute_weapon_ascension_materials(
        homa,
        current_level=1,
        current_ascended=False,
        target_level=90,
        target_ascended=False,
    )
    c5 = {m.key: m for m in res5.core_materials}
    e5 = {m.key: m for m in res5.extra_materials}

    assert res5.total_exp == 9_064_450
    assert res5.mystic_ores_required == 907
    assert res5.total_mora == 1_131_445
    # ceil((5 + 3*14 + 9*14 + 27*6) / 12) * 20 = ceil(335/12)*20 = 28*20 = 560
    assert res5.estimated_resin == 560
    assert c5["grain_of_aerosiderite"].required == 5
    assert c5["piece_of_aerosiderite"].required == 14
    assert c5["bit_of_aerosiderite"].required == 14
    assert c5["chunk_of_aerosiderite"].required == 6
    assert e5["dead_ley_line_branch"].required == 23
    assert e5["dead_ley_line_leaves"].required == 27
    assert e5["ley_line_sprout"].required == 41
    assert e5["slime_condensate"].required == 15
    assert e5["slime_secretions"].required == 23
    assert e5["slime_concentrate"].required == 27
    assert e5["mystic_enhancement_ore"].required == 907
    assert e5["mora"].required == 1_131_445


def test_weapon_all_ascension_boundaries_and_intermediate_levels() -> None:
    homa = get_weapon_full_or_none("staff_of_homa")
    assert homa is not None

    # Each single-phase boundary toggle: Lv X (False) -> Lv X+ (True)
    expected_phase_domain = {
        20: ("grain_of_aerosiderite", 5, 10_000),
        40: ("piece_of_aerosiderite", 5, 20_000),
        50: ("piece_of_aerosiderite", 9, 30_000),
        60: ("bit_of_aerosiderite", 5, 45_000),
        70: ("bit_of_aerosiderite", 9, 55_000),
        80: ("chunk_of_aerosiderite", 6, 65_000),
    }
    for lvl, (mat_key, qty, mora) in expected_phase_domain.items():
        step = compute_weapon_ascension_materials(
            homa,
            current_level=lvl,
            current_ascended=False,
            target_level=lvl,
            target_ascended=True,
        )
        c_map = {m.key: m.required for m in step.core_materials}
        assert len(c_map) == 4
        assert c_map[mat_key] == qty
        assert all(v == 0 for k, v in c_map.items() if k != mat_key)
        assert step.total_exp == 0
        assert step.mystic_ores_required == 0
        assert step.total_mora == mora

    # 80+ -> 90 has ZERO ascension mats, only Lv 80->90 EXP & EXP Mora
    lv80_asc = compute_weapon_ascension_materials(
        homa,
        current_level=80,
        current_ascended=True,
        target_level=90,
        target_ascended=False,
    )
    assert len(lv80_asc.core_materials) == 4
    assert all(m.required == 0 for m in lv80_asc.core_materials)
    assert lv80_asc.total_exp == 3_714_775
    assert lv80_asc.mystic_ores_required == 372
    assert lv80_asc.total_mora == 371_477
    assert lv80_asc.estimated_resin == 0

    # Intermediate level 45 -> 75 crosses phases 3, 4, 5
    mid = compute_weapon_ascension_materials(
        homa,
        current_level=45,
        current_ascended=False,
        target_level=75,
        target_ascended=False,
    )
    assert mid.total_exp == WEAPON_5_EXP_CUMULATIVE[75] - WEAPON_5_EXP_CUMULATIVE[45]
    c_mid = {m.key: m.required for m in mid.core_materials}
    assert c_mid["piece_of_aerosiderite"] == 9
    assert c_mid["bit_of_aerosiderite"] == 5 + 9


def test_weapon_calculate_endpoint_validation_and_404(client: TestClient) -> None:
    ok_res = client.post(
        "/api/planner/weapons/calculate",
        json={
            "weapon_key": "favonius_sword",
            "current_level": 80,
            "current_ascended": False,
            "target_level": 90,
        },
    )
    assert ok_res.status_code == 200
    body = ok_res.json()
    assert body["weapon_name"] == "Favonius Sword"
    assert body["estimated_resin"] > 0
    assert body["mystic_ores_required"] == 248

    # Non-boundary level normalizes current_ascended/target_ascended to False
    norm_res = client.post(
        "/api/planner/weapons/calculate",
        json={
            "weapon_key": "favonius_sword",
            "current_level": 55,
            "current_ascended": True,
            "target_level": 90,
            "target_ascended": True,
        },
    )
    assert norm_res.status_code == 200
    assert norm_res.json()["current_ascended"] is False
    assert norm_res.json()["target_ascended"] is False

    # 80+ -> 80 rejected with 422
    assert (
        client.post(
            "/api/planner/weapons/calculate",
            json={
                "weapon_key": "favonius_sword",
                "current_level": 80,
                "current_ascended": True,
                "target_level": 80,
                "target_ascended": False,
            },
        ).status_code
        == 422
    )
    # target < current -> 422
    assert (
        client.post(
            "/api/planner/weapons/calculate",
            json={"weapon_key": "favonius_sword", "current_level": 70, "target_level": 60},
        ).status_code
        == 422
    )
    # unknown weapon -> 404
    assert (
        client.post(
            "/api/planner/weapons/calculate",
            json={"weapon_key": "nonexistent_weapon_xyz"},
        ).status_code
        == 404
    )


# ---------------------------------------------------------------------------
# 2. Catalog Integrity & Backwards Compatibility
# ---------------------------------------------------------------------------


def test_weapons_full_catalog_integrity_and_legacy_compat() -> None:
    weapons = load_weapons_full()
    assert len(weapons) >= 200

    allowed_days = {
        ("Monday", "Thursday", "Sunday"),
        ("Tuesday", "Friday", "Sunday"),
        ("Wednesday", "Saturday", "Sunday"),
    }
    regions = {w.domain_region for w in weapons}
    assert {
        "Mondstadt",
        "Liyue",
        "Inazuma",
        "Sumeru",
        "Fontaine",
        "Natlan",
        "Nod-Krai",
        "Snezhnaya",
    }.issubset(regions)

    series = {w.material_series for w in weapons}
    assert len(series) == 24

    seen_keys: set[str] = set()
    for w in weapons:
        assert w.key not in seen_keys
        seen_keys.add(w.key)
        assert tuple(w.open_days) in allowed_days
        assert len(w.domain_materials) == 4
        assert len(w.elite_materials) == 3
        assert len(w.common_materials) == 3

    legacy_weapons = json.loads((DATA_DIR / "weapons.json").read_text(encoding="utf-8"))
    by_name = {w.name: w for w in weapons}
    for lw in legacy_weapons:
        match = by_name[lw["name"]]
        assert match.rarity == lw["rarity"]
        assert match.weapon_type == lw["weapon_type"]
        assert match.material_series == lw["material_series"]
        assert match.domain_name == lw["domain_name"]
        assert match.open_days == lw["open_days"]
        assert match.domain_materials[3] == lw["material_name"]

    domains = json.loads((DATA_DIR / "domains.json").read_text(encoding="utf-8"))
    assert len([d for d in domains if d["category"] == "talent"]) == 24
    assert len([d for d in domains if d["category"] == "weapon"]) == 24


# ---------------------------------------------------------------------------
# 3. SQLite Migration, Weapon Builds CRUD & Partial PATCH Edge Cases
# ---------------------------------------------------------------------------


async def test_weapon_builds_migration_idempotent(tmp_path: Path) -> None:
    db_path = tmp_path / "legacy_weapon_builds.db"
    conn = await aiosqlite.connect(str(db_path))
    await conn.executescript(
        """
        CREATE TABLE weapon_builds (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            weapon_key TEXT NOT NULL,
            weapon_name TEXT NOT NULL,
            weapon_type TEXT NOT NULL CHECK (
                weapon_type IN ('Sword', 'Claymore', 'Polearm', 'Catalyst', 'Bow')
            ),
            rarity INTEGER NOT NULL CHECK (rarity IN (4, 5)),
            is_prefarm INTEGER NOT NULL DEFAULT 0 CHECK (is_prefarm IN (0, 1)),
            equipped_by TEXT,
            current_level INTEGER NOT NULL DEFAULT 1 CHECK (current_level BETWEEN 1 AND 90),
            current_ascended INTEGER NOT NULL DEFAULT 0 CHECK (current_ascended IN (0, 1)),
            target_level INTEGER NOT NULL DEFAULT 90 CHECK (target_level BETWEEN 1 AND 90),
            progress_json TEXT NOT NULL DEFAULT '{}',
            completed INTEGER NOT NULL DEFAULT 0 CHECK (completed IN (0, 1)),
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );
        INSERT INTO weapon_builds (
            weapon_key, weapon_name, weapon_type, rarity, is_prefarm, equipped_by,
            current_level, current_ascended, target_level, progress_json, completed,
            created_at, updated_at
        ) VALUES (
            'favonius_sword', 'Favonius Sword', 'Sword', 4, 0, 'Bennett',
            80, 0, 90, '{}', 0, '2026-12-08T00:00:00Z', '2026-12-08T00:00:00Z'
        );
        """
    )
    await conn.commit()
    await conn.close()

    db1 = Database(str(db_path))
    c1 = await db1.connect()
    try:
        async with c1.execute("PRAGMA table_info(weapon_builds);") as cur:
            cols = {row[1] for row in await cur.fetchall()}
        assert {"refinement", "target_ascended"}.issubset(cols)
        async with c1.execute("SELECT * FROM weapon_builds;") as cur:
            rows = await cur.fetchall()
        assert len(rows) == 1
        assert rows[0]["refinement"] == 1
        assert rows[0]["target_ascended"] == 0
    finally:
        await db1.close()

    db2 = Database(str(db_path))
    c2 = await db2.connect()
    try:
        async with c2.execute("SELECT COUNT(*) FROM weapon_builds;") as cur:
            row = await cur.fetchone()
            assert row is not None and row[0] == 1
    finally:
        await db2.close()


def test_weapon_builds_crud_partial_patches_and_persistence(tmp_path: Path) -> None:
    db_path = str(tmp_path / "weapon_builds.db")
    settings = Settings(MOCK_MODE=True, DATABASE_PATH=db_path)

    app1 = create_app(settings)
    with TestClient(
        app1,
        base_url="http://127.0.0.1:8000",
        headers={"X-Genshin-Companion-Action": "api"},
    ) as tc1:
        assert (
            tc1.post("/api/planner/weapons/builds", json={"weapon_key": "unknown_wep"}).status_code
            == 404
        )
        assert (
            tc1.post(
                "/api/planner/weapons/builds",
                json={
                    "weapon_key": "favonius_sword",
                    "current_level": 80,
                    "current_ascended": True,
                    "target_level": 80,
                    "target_ascended": False,
                },
            ).status_code
            == 422
        )

        b1_res = tc1.post(
            "/api/planner/weapons/builds",
            json={
                "weapon_key": "favonius_sword",
                "is_prefarm": False,
                "equipped_by": "  Bennett  ",
                "refinement": 5,
                "current_level": 80,
                "current_ascended": True,
                "target_level": 90,
                "progress": {"mora": 50_000, "invalid_key": 999},
            },
        )
        assert b1_res.status_code == 201
        b1 = b1_res.json()
        assert b1["equipped_by"] == "Bennett"
        assert b1["refinement"] == 5
        assert b1["current_ascended"] is True
        assert len(b1["core_materials"]) == 4
        assert all(m["required"] == 0 for m in b1["core_materials"])
        e1 = {m["key"]: m for m in b1["extra_materials"]}
        assert e1["mora"]["owned"] == 50_000

        b2_res = tc1.post(
            "/api/planner/weapons/builds",
            json={"weapon_key": "staff_of_homa", "is_prefarm": True},
        )
        assert b2_res.status_code == 201
        b2 = b2_res.json()

        # Partial level PATCH on b1 from 80+ -> 85 must normalize & persist current_ascended=False
        p_lvl = tc1.patch(
            f"/api/planner/weapons/builds/{b1['id']}",
            json={"current_level": 85},
        )
        assert p_lvl.status_code == 200
        assert p_lvl.json()["current_level"] == 85
        assert p_lvl.json()["current_ascended"] is False

        # Explicit equipped_by: null clears equipped_by in SQLite
        p_clear = tc1.patch(
            f"/api/planner/weapons/builds/{b1['id']}",
            json={"equipped_by": None, "is_prefarm": True},
        )
        assert p_clear.status_code == 200
        assert p_clear.json()["equipped_by"] is None
        assert p_clear.json()["is_prefarm"] is True

        # Explicit null on non-nullable fields -> 422
        for bad_patch in (
            {"refinement": None},
            {"current_level": None},
            {"current_ascended": None},
            {"target_level": None},
            {"target_ascended": None},
            {"completed": None},
            {"is_prefarm": None},
        ):
            assert (
                tc1.patch(f"/api/planner/weapons/builds/{b1['id']}", json=bad_patch).status_code
                == 422
            )

        # Material progress PATCH on b2
        mat_res = tc1.patch(
            f"/api/planner/weapons/builds/{b2['id']}/materials/chunk_of_aerosiderite",
            json={"owned_count": 6},
        )
        assert mat_res.status_code == 200
        assert mat_res.json()["estimated_resin"] < b2["estimated_resin"]
        assert (
            tc1.patch(
                f"/api/planner/weapons/builds/{b2['id']}/materials/not_a_homa_mat",
                json={"owned_count": 1},
            ).status_code
            == 404
        )
        assert (
            tc1.patch(
                "/api/planner/weapons/builds/999999/materials/mora",
                json={"owned_count": 100},
            ).status_code
            == 404
        )

        # Complete b1 -> ordered after active b2
        done = tc1.patch(f"/api/planner/weapons/builds/{b1['id']}", json={"completed": True})
        assert done.status_code == 200
        listed = tc1.get("/api/planner/weapons/builds").json()
        assert [b["id"] for b in listed] == [b2["id"], b1["id"]]
        active = tc1.get("/api/planner/weapons/builds?completed=false").json()
        assert [b["id"] for b in active] == [b2["id"]]

        # Delete b2
        assert tc1.delete(f"/api/planner/weapons/builds/{b2['id']}").status_code == 204
        assert tc1.delete(f"/api/planner/weapons/builds/{b2['id']}").status_code == 404

        # Preserves /api/planner/goals backwards compatibility
        goal_res = tc1.post(
            "/api/planner/goals",
            json={
                "goal_type": "weapon",
                "target_name": "Favonius Sword",
                "material_name": "Tile of Decarabian's Tower",
                "domain_name": "Cecilia Garden",
                "open_days": ["Monday", "Thursday", "Sunday"],
            },
        )
        assert goal_res.status_code == 201

    # Restart app -> verify SQLite persistence of normalized current_ascended & equipped_by=None
    app2 = create_app(settings)
    with TestClient(
        app2,
        base_url="http://127.0.0.1:8000",
        headers={"X-Genshin-Companion-Action": "api"},
    ) as tc2:
        reloaded = tc2.get("/api/planner/weapons/builds").json()
        assert len(reloaded) == 1
        assert reloaded[0]["id"] == b1["id"]
        assert reloaded[0]["equipped_by"] is None
        assert reloaded[0]["current_level"] == 85
        assert reloaded[0]["current_ascended"] is False
        assert reloaded[0]["completed"] is True


# ---------------------------------------------------------------------------
# 4. HoyolabService.get_weapon_roster() Mock, Single-Flight Sharing & Safety
# ---------------------------------------------------------------------------


async def test_weapon_roster_mock_mode_multi_copy_and_no_client() -> None:
    clock = FakeClock(datetime(2026, 12, 9, 10, 0, 0, tzinfo=UTC))
    service = HoyolabService(Settings(MOCK_MODE=True), clock=clock)
    with patch.object(
        genshin,
        "Client",
        side_effect=AssertionError("Must not instantiate genshin.Client in MOCK_MODE"),
    ):
        roster = await service.get_weapon_roster()

    assert roster.is_mock is True
    assert roster.stale is False
    assert roster.roster_source == "mock"
    assert roster.equipped_count == 11
    assert roster.catalog_total_count == len(load_weapons_full())
    assert roster.total_count == roster.catalog_total_count + 1

    fav_copies = [w for w in roster.weapons if w.key == "favonius_sword" and w.owned]
    assert len(fav_copies) == 2
    assert {(w.equipped_by, w.current_level, w.refinement) for w in fav_copies} == {
        ("Bennett", 80, 5),
        ("Traveler", 50, 2),
    }


async def test_weapon_and_character_roster_single_flight_sharing_and_defensive_extraction() -> None:
    clock = FakeClock(datetime(2026, 12, 9, 10, 0, 0, tzinfo=UTC))
    calls = {"accounts": 0, "characters": 0}

    class FakeClient:
        async def get_game_accounts(self):
            calls["accounts"] += 1
            return [SimpleNamespace(game_biz="hk4e_global", uid=800555222)]

        async def get_genshin_characters(self, uid: int):
            calls["characters"] += 1
            await asyncio.sleep(0.02)
            assert uid == 800555222
            return [
                SimpleNamespace(
                    name="Bennett",
                    level=80,
                    weapon=SimpleNamespace(name="Favonius Sword", level=80, refinement=5),
                ),
                SimpleNamespace(
                    name="Aether",
                    level=50,
                    weapon=SimpleNamespace(name="Favonius Sword", level=50, refinement=2),
                ),
                SimpleNamespace(
                    name="Raiden Shogun",
                    level=90,
                    weapon=SimpleNamespace(name='"The Catch"', level=90, refinement=5),
                ),
                SimpleNamespace(
                    name="Amber",
                    level=20,
                    weapon=SimpleNamespace(name="Dull Blade", level=10, refinement=1),
                ),
                SimpleNamespace(name="Furina", level=90),  # no .weapon attribute
            ]

    settings = Settings(
        MOCK_MODE=False,
        HOYOLAB_LTUID_V2="999",
        HOYOLAB_LTOKEN_V2="secret_tok",
        HOYOLAB_ROSTER_CACHE_TTL_SECONDS=1200,
    )
    service = HoyolabService(settings, client_factory=lambda _: FakeClient(), clock=clock)

    char_roster, weapon_roster = await asyncio.gather(
        service.get_roster(),
        service.get_weapon_roster(),
    )
    assert calls["accounts"] == 1
    assert calls["characters"] == 1
    assert char_roster.owned_count == 5
    assert weapon_roster.equipped_count == 3

    equipped_tuples = {
        (w.key, w.equipped_by, w.current_level, w.refinement)
        for w in weapon_roster.weapons
        if w.owned
    }
    assert equipped_tuples == {
        ("favonius_sword", "Bennett", 80, 5),
        ("favonius_sword", "Traveler", 50, 2),
        ("the_catch", "Raiden Shogun", 90, 5),
    }


async def test_weapon_roster_http_fallback_and_secret_redaction(
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture,
) -> None:
    app = create_app(
        Settings(
            MOCK_MODE=False,
            DATABASE_PATH=str(tmp_path / "wep_fallback.db"),
        )
    )
    with TestClient(
        app,
        base_url="http://127.0.0.1:8000",
        headers={"X-Genshin-Companion-Action": "api"},
    ) as tc:
        res = tc.get("/api/planner/weapons/roster")
        assert res.status_code == 200
        body = res.json()
        assert body["roster_source"] == "catalog_fallback"
        assert body["stale"] is True
        assert body["equipped_count"] == 0
        assert body["catalog_total_count"] == len(load_weapons_full())
        assert body["total_count"] == body["catalog_total_count"]

    secret = "WEAPON_ROSTER_SECRET_XYZ"

    class ExplodingClient:
        async def get_genshin_characters(self, uid: int):
            raise RuntimeError(f"Rejected ltoken_v2={secret}")

    settings = Settings(
        MOCK_MODE=False,
        HOYOLAB_LTUID_V2="555",
        HOYOLAB_LTOKEN_V2=secret,
        GENSHIN_UID=812345678,
    )
    service = HoyolabService(settings, client_factory=lambda _: ExplodingClient())
    with caplog.at_level(logging.DEBUG):
        fallback = await service.get_weapon_roster()
    assert fallback.roster_source == "catalog_fallback"
    assert fallback.stale is True
    assert secret not in (fallback.error or "")
    assert secret not in caplog.text
