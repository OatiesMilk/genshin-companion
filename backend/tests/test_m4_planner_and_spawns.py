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
from app.services import material_spawns as spawns_service
from app.services.ascension import (
    LEVEL_EXP_CUMULATIVE,
    compute_ascension_materials,
    get_character_full_or_none,
    load_characters_full,
    slugify,
)
from app.services.hoyolab import HoyolabService
from scripts.fetch_material_spawns import (
    DEFAULT_META_PATH,
    detail_v2_to_world,
    run_fetch,
)

_FALLBACK_TEYVAT_META = {
    "map_version": "bd70cde160dbd523926208d9fa8961a1",
    "res_tier": "N2",
    "origin_native": [24207, 16411],
    "crop_x0_native": 6601.0,
    "crop_y0_native": 4553.5,
    "side_native": 23661,
    "canvas_size": 6144,
}


class FakeClock:
    def __init__(self, initial: datetime) -> None:
        self.now = initial

    def __call__(self) -> datetime:
        return self.now

    def advance(self, seconds: int) -> None:
        self.now = self.now + timedelta(seconds=seconds)


# ---------------------------------------------------------------------------
# 1. Official Ascension, Talent & Resin Math
# ---------------------------------------------------------------------------


def test_ascension_math_1_to_90_and_80_vs_80_plus_boundary() -> None:
    furina = get_character_full_or_none("furina")
    assert furina is not None
    assert LEVEL_EXP_CUMULATIVE[1] == 0
    assert LEVEL_EXP_CUMULATIVE[90] == 8_362_650

    # 1 -> 90 with talents 1/1/1 -> 1/1/1
    full_lv = compute_ascension_materials(
        furina,
        current_level=1,
        current_ascended=False,
        target_level=90,
        normal_current=1,
        normal_target=1,
        skill_current=1,
        skill_target=1,
        burst_current=1,
        burst_target=1,
    )
    core_map = {item.key: item for item in full_lv.core_materials}
    extra_map = {item.key: item for item in full_lv.extra_materials}

    assert full_lv.total_exp == 8_362_650
    assert full_lv.total_mora == 420_000 + 1_672_530
    assert extra_map["heros_wit"].required == 419
    assert extra_map["mora"].required == 2_092_530
    assert core_map["lakelight_lily"].required == 168
    assert core_map["lakelight_lily"].map_material_key == "lakelight_lily"
    boss_item = core_map["water_that_failed_to_transcend"]
    assert boss_item.required == 46
    assert boss_item.map_material_key == "water_that_failed_to_transcend"
    assert extra_map["varunada_lazurite_sliver"].required == 1
    assert extra_map["varunada_lazurite_fragment"].required == 9
    assert extra_map["varunada_lazurite_chunk"].required == 9
    assert extra_map["varunada_lazurite_gemstone"].required == 6
    assert extra_map["whopperflower_nectar"].required == 18
    assert extra_map["shimmering_nectar"].required == 30
    assert extra_map["energy_nectar"].required == 36
    # Resin: ceil(46 / 2.5) * 40 = 19 * 40 = 760
    assert full_lv.estimated_resin == 760

    # Lv 80 (unascended) -> 90 includes Phase 6
    lv80_unasc = compute_ascension_materials(
        furina,
        current_level=80,
        current_ascended=False,
        target_level=90,
        normal_current=1,
        normal_target=1,
        skill_current=1,
        skill_target=1,
        burst_current=1,
        burst_target=1,
    )
    c80 = {item.key: item for item in lv80_unasc.core_materials}
    e80 = {item.key: item for item in lv80_unasc.extra_materials}
    assert c80["lakelight_lily"].required == 60
    assert c80["water_that_failed_to_transcend"].required == 20
    assert e80["varunada_lazurite_gemstone"].required == 6
    assert e80["energy_nectar"].required == 24
    assert e80["heros_wit"].required == 172
    assert lv80_unasc.total_mora == 120_000 + 684_625

    # Lv 80+ (ascended) -> 90 has ZERO ascension materials, only EXP + EXP Mora
    lv80_asc = compute_ascension_materials(
        furina,
        current_level=80,
        current_ascended=True,
        target_level=90,
        normal_current=1,
        normal_target=1,
        skill_current=1,
        skill_target=1,
        burst_current=1,
        burst_target=1,
    )
    assert lv80_asc.core_materials == []
    e80p = {item.key: item for item in lv80_asc.extra_materials}
    assert set(e80p.keys()) == {"heros_wit", "mora"}
    assert e80p["heros_wit"].required == 172
    assert lv80_asc.total_mora == 684_625
    assert lv80_asc.estimated_resin == 0


def test_talent_math_9_and_10_intermediate_levels_and_traveler_zero_boss() -> None:
    furina = get_character_full_or_none("furina")
    assert furina is not None

    # Talents 1/1/1 -> 9/9/9 (isolated at Lv 90 -> 90)
    t9 = compute_ascension_materials(
        furina,
        current_level=90,
        current_ascended=True,
        target_level=90,
        normal_current=1,
        normal_target=9,
        skill_current=1,
        skill_target=9,
        burst_current=1,
        burst_target=9,
    )
    c9 = {item.key: item for item in t9.core_materials}
    e9 = {item.key: item for item in t9.extra_materials}
    assert t9.total_mora == 952_500 * 3
    assert c9["teachings_of_justice"].required == 3 * 3
    assert c9["guide_to_justice"].required == 21 * 3
    assert c9["philosophies_of_justice"].required == 22 * 3
    assert c9["lightless_mass"].required == 4 * 3
    assert "crown_of_insight" not in c9
    assert e9["whopperflower_nectar"].required == 6 * 3
    assert e9["shimmering_nectar"].required == 22 * 3
    assert e9["energy_nectar"].required == 19 * 3
    # Resin: books t2_equiv = 9 + 3*63 + 9*66 = 792 -> ceil(792/9)*20 = 88*20 = 1760
    # weekly: ceil(12/2.4)*30 = 5*30 = 150 -> total = 1910
    assert t9.estimated_resin == 1910

    # Talents 1/1/1 -> 10/10/10
    t10 = compute_ascension_materials(
        furina,
        current_level=90,
        current_ascended=True,
        target_level=90,
        normal_current=1,
        normal_target=10,
        skill_current=1,
        skill_target=10,
        burst_current=1,
        burst_target=10,
    )
    c10 = {item.key: item for item in t10.core_materials}
    e10 = {item.key: item for item in t10.extra_materials}
    assert t10.total_mora == 1_652_500 * 3
    assert c10["teachings_of_justice"].required == 9
    assert c10["guide_to_justice"].required == 63
    assert c10["philosophies_of_justice"].required == 114
    assert c10["lightless_mass"].required == 18
    assert c10["crown_of_insight"].required == 3
    assert e10["energy_nectar"].required == 31 * 3

    # Partial owned progress reduces estimated_resin deterministically
    t9_partial = compute_ascension_materials(
        furina,
        current_level=90,
        current_ascended=True,
        target_level=90,
        normal_current=1,
        normal_target=9,
        skill_current=1,
        skill_target=9,
        burst_current=1,
        burst_target=9,
        progress={"philosophies_of_justice": 66, "lightless_mass": 12},
    )
    # Remaining books: 9 + 3*63 = 198 -> ceil(198/9)*20 = 22*20 = 440; weekly = 0
    assert t9_partial.estimated_resin == 440

    # Intermediate level 45 -> 75 (crosses phases 3, 4, 5)
    mid = compute_ascension_materials(
        furina,
        current_level=45,
        current_ascended=False,
        target_level=75,
        normal_current=4,
        normal_target=7,
        skill_current=6,
        skill_target=6,
        burst_current=1,
        burst_target=1,
    )
    c_mid = {item.key: item for item in mid.core_materials}
    assert c_mid["water_that_failed_to_transcend"].required == 4 + 8 + 12
    assert c_mid["lakelight_lily"].required == 20 + 30 + 45

    # Traveler has 0 World Boss drops and Brilliant Diamond gems
    traveler = get_character_full_or_none("traveler")
    assert traveler is not None
    assert traveler.boss_drop_key is None
    trav_res = compute_ascension_materials(
        traveler,
        current_level=1,
        current_ascended=False,
        target_level=90,
        normal_current=1,
        normal_target=1,
        skill_current=1,
        skill_target=1,
        burst_current=1,
        burst_target=1,
    )
    assert all(item.category != "world_boss" for item in trav_res.core_materials)
    assert any(item.key == "brilliant_diamond_gemstone" for item in trav_res.extra_materials)
    assert trav_res.estimated_resin == 0


def test_calculate_endpoint_validation_and_404(client: TestClient) -> None:
    ok_res = client.post(
        "/api/planner/calculate",
        json={
            "character_key": "furina",
            "current_level": 80,
            "current_ascended": False,
            "target_level": 90,
            "normal_current": 1,
            "normal_target": 9,
            "skill_current": 1,
            "skill_target": 9,
            "burst_current": 1,
            "burst_target": 9,
        },
    )
    assert ok_res.status_code == 200
    body = ok_res.json()
    assert body["character_name"] == "Furina"
    assert isinstance(body["open_today"], bool)
    assert body["estimated_resin"] > 0

    assert (
        client.post(
            "/api/planner/calculate",
            json={"character_key": "unknown_char_xyz"},
        ).status_code
        == 404
    )
    assert (
        client.post(
            "/api/planner/calculate",
            json={
                "character_key": "furina",
                "current_level": 80,
                "target_level": 70,
            },
        ).status_code
        == 422
    )
    assert (
        client.post(
            "/api/planner/calculate",
            json={
                "character_key": "furina",
                "skill_current": 8,
                "skill_target": 6,
            },
        ).status_code
        == 422
    )


# ---------------------------------------------------------------------------
# 2. SQLite Idempotent Migration on Pre-M4 Database
# ---------------------------------------------------------------------------


async def test_sqlite_idempotent_migration_from_pre_m4_db(tmp_path: Path) -> None:
    db_path = tmp_path / "pre_m4.db"
    conn = await aiosqlite.connect(str(db_path))
    await conn.executescript(
        """
        CREATE TABLE respawn_timers (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            label TEXT NOT NULL,
            category TEXT NOT NULL CHECK (category IN ('local_specialty', 'world_boss', 'custom')),
            duration_seconds INTEGER NOT NULL CHECK (duration_seconds >= 1),
            started_at TEXT NOT NULL,
            expires_at TEXT NOT NULL
        );
        INSERT INTO respawn_timers (label, category, duration_seconds, started_at, expires_at)
        VALUES (
            'Pre-M4 Silk Flower', 'local_specialty', 172800,
            '2026-12-08T00:00:00Z', '2026-12-10T00:00:00Z'
        );
        """
    )
    await conn.commit()
    await conn.close()

    # First connect migrates cleanly without losing rows
    db1 = Database(str(db_path))
    c1 = await db1.connect()
    try:
        async with c1.execute("PRAGMA table_info(respawn_timers);") as cur:
            cols = {row[1] for row in await cur.fetchall()}
        assert {"material_key", "harvested_count"}.issubset(cols)

        async with c1.execute(
            "SELECT name FROM sqlite_master WHERE type = 'index' "
            "AND name = 'idx_respawn_timers_material_key';"
        ) as cur:
            assert await cur.fetchone() is not None

        async with c1.execute("SELECT * FROM respawn_timers;") as cur:
            rows = await cur.fetchall()
        assert len(rows) == 1
        assert rows[0]["label"] == "Pre-M4 Silk Flower"
        assert rows[0]["material_key"] is None
        assert rows[0]["harvested_count"] == 1

        async with c1.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table' "
            "AND name IN ('character_builds', 'material_node_states');"
        ) as cur:
            new_tables = {row[0] for row in await cur.fetchall()}
        assert new_tables == {"character_builds", "material_node_states"}
    finally:
        await db1.close()

    # Second connect is completely idempotent
    db2 = Database(str(db_path))
    c2 = await db2.connect()
    try:
        async with c2.execute("SELECT COUNT(*) FROM respawn_timers;") as cur:
            row = await cur.fetchone()
            assert row is not None and row[0] == 1
    finally:
        await db2.close()


# ---------------------------------------------------------------------------
# 3. HoyolabService.get_roster() Mock, Live Cache, Safety & Secret Redaction
# ---------------------------------------------------------------------------


async def test_roster_mock_mode_and_ttl_clamping() -> None:
    low = Settings(MOCK_MODE=False, HOYOLAB_ROSTER_CACHE_TTL_SECONDS=60)
    mid = Settings(MOCK_MODE=False, HOYOLAB_ROSTER_CACHE_TTL_SECONDS=1200)
    high = Settings(MOCK_MODE=False, HOYOLAB_ROSTER_CACHE_TTL_SECONDS=7200)
    assert low.effective_roster_cache_ttl_seconds == 900
    assert mid.effective_roster_cache_ttl_seconds == 1200
    assert high.effective_roster_cache_ttl_seconds == 1800

    clock = FakeClock(datetime(2026, 12, 9, 10, 0, 0, tzinfo=UTC))
    service = HoyolabService(Settings(MOCK_MODE=True), clock=clock)
    with patch.object(
        genshin,
        "Client",
        side_effect=AssertionError("Must not call live Client in MOCK_MODE"),
    ):
        roster = await service.get_roster()
    assert roster.is_mock is True
    assert roster.stale is False
    assert roster.roster_source == "mock"
    assert 10 <= roster.owned_count <= 12
    assert roster.total_count == len(load_characters_full())
    owned_chars = [c for c in roster.characters if c.owned]
    assert len(owned_chars) == roster.owned_count
    assert all(40 <= c.current_level <= 90 for c in owned_chars)
    assert all(c.current_level == 1 for c in roster.characters if not c.owned)


async def test_roster_live_cache_single_flight_readonly_and_traveler_mapping() -> None:
    clock = FakeClock(datetime(2026, 12, 9, 10, 0, 0, tzinfo=UTC))
    calls = {"characters": 0, "accounts": 0}

    class FakeClient:
        async def get_game_accounts(self):
            calls["accounts"] += 1
            return [SimpleNamespace(game_biz="hk4e_global", uid=800555111)]

        async def get_genshin_characters(self, uid: int, *, lang: str | None = None):
            calls["characters"] += 1
            await asyncio.sleep(0.02)
            assert uid == 800555111
            return [
                SimpleNamespace(name="furina", level=90),
                SimpleNamespace(name="Lumine", level=70),
                SimpleNamespace(name="Bennett", level=80),
            ]

        async def update_settings(self, *args, **kwargs):
            raise AssertionError(
                "Read-only policy violation: update_settings must NEVER be called!"
            )

    settings = Settings(
        MOCK_MODE=False,
        HOYOLAB_LTUID_V2="999",
        HOYOLAB_LTOKEN_V2="secret_roster_tok",
        HOYOLAB_ROSTER_CACHE_TTL_SECONDS=1200,
    )
    service = HoyolabService(settings, client_factory=lambda _: FakeClient(), clock=clock)

    # 10 concurrent calls trigger only 1 upstream call
    results = await asyncio.gather(*(service.get_roster() for _ in range(10)))
    assert calls["accounts"] == 1
    assert calls["characters"] == 1
    first = results[0]
    assert first.roster_source == "hoyolab"
    assert first.owned_count == 3
    by_key = {c.key: c for c in first.characters}
    assert by_key["furina"].owned is True and by_key["furina"].current_level == 90
    assert by_key["traveler"].owned is True and by_key["traveler"].current_level == 70
    assert by_key["bennett"].owned is True and by_key["bennett"].current_level == 80
    assert by_key["mavuika"].owned is False and by_key["mavuika"].current_level == 1

    # refresh=True within 899s must NOT call upstream
    clock.advance(899)
    cached_resp = await service.get_roster(refresh=True)
    assert calls["characters"] == 1
    assert cached_resp.roster_source == "cache"

    # At 900s, refresh=True is allowed
    clock.advance(1)
    refreshed = await service.get_roster(refresh=True)
    assert calls["characters"] == 2
    assert refreshed.roster_source == "hoyolab"


async def test_roster_missing_cookies_and_upstream_failure_fallback_and_secret_redaction(
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture,
) -> None:
    # Missing cookies -> HTTP 200 catalog_fallback
    app = create_app(
        Settings(
            MOCK_MODE=False,
            DATABASE_PATH=str(tmp_path / "roster_fallback.db"),
        )
    )
    with TestClient(
        app,
        base_url="http://127.0.0.1:8000",
        headers={"X-Genshin-Companion-Action": "api"},
    ) as tc:
        res = tc.get("/api/planner/roster")
        assert res.status_code == 200
        body = res.json()
        assert body["roster_source"] == "catalog_fallback"
        assert body["stale"] is True
        assert body["owned_count"] == 0
        assert body["total_count"] == len(load_characters_full())

    # Upstream failure -> cooldown >= 900s + secret redaction + isolated from notes lock/cooldown
    secret = "ROSTER_SECRET_VALUE_999"
    clock = FakeClock(datetime(2026, 12, 9, 10, 0, 0, tzinfo=UTC))
    fail_roster = True
    roster_attempts = 0
    notes_attempts = 0

    class MixedClient:
        async def get_genshin_characters(self, uid: int):
            nonlocal roster_attempts
            roster_attempts += 1
            if fail_roster:
                raise RuntimeError(f"Rejected ltoken_v2={secret}")
            return [SimpleNamespace(name="Zhongli", level=90)]

        async def get_genshin_notes(self, uid: int, *, autoauth: bool = True):
            nonlocal notes_attempts
            notes_attempts += 1
            return SimpleNamespace(
                current_resin=120,
                max_resin=200,
                remaining_resin_recovery_time=timedelta(seconds=38400),
                completed_commissions=2,
                max_commissions=4,
                claimed_commission_reward=False,
                current_realm_currency=1000,
                max_realm_currency=2400,
                remaining_transformer_recovery_time=None,
                expeditions=[],
            )

    settings = Settings(
        MOCK_MODE=False,
        HOYOLAB_LTUID_V2="555",
        HOYOLAB_LTOKEN_V2=secret,
        GENSHIN_UID=812345678,
    )
    service = HoyolabService(settings, client_factory=lambda _: MixedClient(), clock=clock)

    with caplog.at_level(logging.DEBUG):
        fallback = await service.get_roster()
    assert fallback.roster_source == "catalog_fallback"
    assert fallback.stale is True
    assert secret not in (fallback.error or "")
    assert secret not in caplog.text

    # Roster cooldown does NOT block notes!
    notes, _ = await service.get_notes()
    assert notes_attempts == 1
    assert notes.current_resin == 120

    # Within 900s cooldown, roster does not hit upstream again
    clock.advance(899)
    await service.get_roster(refresh=True)
    assert roster_attempts == 1

    # Past 900s cooldown, succeeds and caches
    clock.advance(2)
    fail_roster = False
    ok = await service.get_roster()
    assert roster_attempts == 2
    assert ok.roster_source == "hoyolab"
    assert ok.owned_count == 1

    # Subsequent failure past TTL returns stale cache
    clock.advance(1201)
    fail_roster = True
    stale = await service.get_roster()
    assert stale.roster_source == "cache"
    assert stale.stale is True
    assert stale.owned_count == 1
    assert secret not in (stale.error or "")


# ---------------------------------------------------------------------------
# 4. Character Builds CRUD, Material Progress & Restart Persistence
# ---------------------------------------------------------------------------


def test_character_builds_crud_validation_and_persistence(tmp_path: Path) -> None:
    db_path = str(tmp_path / "builds.db")
    settings = Settings(MOCK_MODE=True, DATABASE_PATH=db_path)

    app1 = create_app(settings)
    with TestClient(
        app1,
        base_url="http://127.0.0.1:8000",
        headers={"X-Genshin-Companion-Action": "api"},
    ) as tc1:
        # 404 unknown character, 422 invalid range
        assert tc1.post("/api/planner/builds", json={"character_key": "nobody"}).status_code == 404
        assert (
            tc1.post(
                "/api/planner/builds",
                json={"character_key": "furina", "current_level": 80, "target_level": 60},
            ).status_code
            == 422
        )

        b1_res = tc1.post(
            "/api/planner/builds",
            json={
                "character_key": "furina",
                "is_prefarm": False,
                "current_level": 80,
                "current_ascended": False,
                "target_level": 90,
                "normal_current": 1,
                "normal_target": 6,
                "skill_current": 1,
                "skill_target": 9,
                "burst_current": 1,
                "burst_target": 9,
                "progress": {"lakelight_lily": 10},
            },
        )
        assert b1_res.status_code == 201
        b1 = b1_res.json()
        assert b1["character_name"] == "Furina"
        b1_core = {m["key"]: m for m in b1["core_materials"]}
        assert b1_core["lakelight_lily"]["owned"] == 10
        assert b1_core["lakelight_lily"]["required"] == 60

        b2_res = tc1.post(
            "/api/planner/builds",
            json={"character_key": "bennett", "is_prefarm": True},
        )
        assert b2_res.status_code == 201
        b2 = b2_res.json()

        # Material progress PATCH
        mat_res = tc1.patch(
            f"/api/planner/builds/{b1['id']}/materials/water_that_failed_to_transcend",
            json={"owned_count": 20},
        )
        assert mat_res.status_code == 200
        m_core = {m["key"]: m for m in mat_res.json()["core_materials"]}
        assert m_core["water_that_failed_to_transcend"]["owned"] == 20
        assert mat_res.json()["estimated_resin"] < b1["estimated_resin"]

        # 404 on unknown material for character or unknown build
        assert (
            tc1.patch(
                f"/api/planner/builds/{b1['id']}/materials/cor_lapis",
                json={"owned_count": 5},
            ).status_code
            == 404
        )
        assert (
            tc1.patch(
                "/api/planner/builds/999999/materials/lakelight_lily",
                json={"owned_count": 5},
            ).status_code
            == 404
        )

        # Build PATCH validation: merged target < current -> 422; explicit null -> 422
        assert (
            tc1.patch(f"/api/planner/builds/{b1['id']}", json={"target_level": 70}).status_code
            == 422
        )
        assert (
            tc1.patch(f"/api/planner/builds/{b1['id']}", json={"completed": None}).status_code
            == 422
        )

        # Complete b1 -> moves after uncompleted b2
        done_res = tc1.patch(
            f"/api/planner/builds/{b1['id']}",
            json={"current_ascended": True, "completed": True},
        )
        assert done_res.status_code == 200
        assert done_res.json()["completed"] is True
        assert done_res.json()["current_ascended"] is True

        listed = tc1.get("/api/planner/builds").json()
        assert [b["id"] for b in listed] == [b2["id"], b1["id"]]
        active = tc1.get("/api/planner/builds?completed=false").json()
        assert [b["id"] for b in active] == [b2["id"]]

        # Delete b2
        assert tc1.delete(f"/api/planner/builds/{b2['id']}").status_code == 204
        assert tc1.delete(f"/api/planner/builds/{b2['id']}").status_code == 404

    # Restart app -> b1 and its progress persist
    app2 = create_app(settings)
    with TestClient(
        app2,
        base_url="http://127.0.0.1:8000",
        headers={"X-Genshin-Companion-Action": "api"},
    ) as tc2:
        reloaded = tc2.get("/api/planner/builds").json()
        assert len(reloaded) == 1
        assert reloaded[0]["id"] == b1["id"]
        assert reloaded[0]["completed"] is True
        r_core = {m["key"]: m for m in reloaded[0]["core_materials"]}
        assert r_core["water_that_failed_to_transcend"]["owned"] == 20


# ---------------------------------------------------------------------------
# 5. Dataset Referential Integrity & Coordinate Transform
# ---------------------------------------------------------------------------


def test_dataset_referential_integrity_and_coordinate_calibration() -> None:
    characters = load_characters_full()
    assert len(characters) >= 100
    spawns_raw = json.loads((DATA_DIR / "material_spawns.json").read_text(encoding="utf-8"))

    allowed_days = {
        ("Monday", "Thursday", "Sunday"),
        ("Tuesday", "Friday", "Sunday"),
        ("Wednesday", "Saturday", "Sunday"),
    }
    seen_keys: set[str] = set()
    for ch in characters:
        assert ch.key not in seen_keys
        seen_keys.add(ch.key)
        assert tuple(ch.open_days) in allowed_days
        assert slugify(ch.talent_books[0]).startswith("teachings_of_")

        spec_canonical = spawns_service.resolve_canonical_material_key(ch.specialty_key)
        assert spec_canonical is not None, f"Missing specialty {ch.specialty_key} for {ch.name}"
        spec_entry = spawns_raw[spec_canonical]
        assert len(spec_entry["nodes"]) >= 1
        assert spec_entry["respawn_seconds"] == 172800
        for node in spec_entry["nodes"]:
            assert -4096.0 <= float(node["x"]) <= 4096.0
            assert -4096.0 <= float(node["y"]) <= 4096.0

        if ch.boss_drop_key is not None:
            boss_canonical = spawns_service.resolve_canonical_material_key(ch.boss_drop_key)
            assert boss_canonical is not None, f"Missing boss {ch.boss_drop_key} for {ch.name}"
            boss_entry = spawns_raw[boss_canonical]
            assert len(boss_entry["nodes"]) >= 1
            assert boss_entry["respawn_seconds"] == 180
            for node in boss_entry["nodes"]:
                assert -4096.0 <= float(node["x"]) <= 4096.0
                assert -4096.0 <= float(node["y"]) <= 4096.0

    # Coordinate transform spot-check against teyvat_meta.json (Geo Hypostasis)
    meta = (
        json.loads(DEFAULT_META_PATH.read_text(encoding="utf-8"))
        if DEFAULT_META_PATH.is_file()
        else _FALLBACK_TEYVAT_META
    )
    wx, wy = detail_v2_to_world(106.5, 2275.5, meta)
    assert wx == pytest.approx(2036.5, abs=0.1)
    assert wy == pytest.approx(-797.2, abs=0.1)

    # Offline generator check validates without network
    validated = run_fetch(offline=True)
    assert len(validated) == len(spawns_raw)


# ---------------------------------------------------------------------------
# 6. Material Overlay Collect/Uncollect, Grouped Timer & Auto-Uncollect
# ---------------------------------------------------------------------------


async def test_material_overlay_grouped_timer_build_sync_and_partial_expiry(
    tmp_path: Path,
) -> None:
    db_path = str(tmp_path / "map_spawns.db")
    db = Database(db_path)
    await db.connect()
    try:
        # Create a build for Furina (uses lakelight_lily, required=60) with initial owned=59
        # and a completed Furina build (must NOT be modified)
        now0 = datetime(2026, 12, 9, 10, 0, 0, tzinfo=UTC)
        app = create_app(Settings(MOCK_MODE=True, DATABASE_PATH=db_path))
        await db.close()

        with TestClient(
            app,
            base_url="http://127.0.0.1:8000",
            headers={"X-Genshin-Companion-Action": "api"},
        ) as tc:
            pin_res = tc.post(
                "/api/map/pins",
                json={
                    "title": "Existing Pin",
                    "category": "custom",
                    "region": "Fontaine",
                    "x": 100.0,
                    "y": 200.0,
                },
            )
            assert pin_res.status_code == 201
            initial_pins = tc.get("/api/map/pins").json()
            assert len(initial_pins) == 1

            b_active = tc.post(
                "/api/planner/builds",
                json={
                    "character_key": "furina",
                    "current_level": 80,
                    "current_ascended": False,
                    "target_level": 90,
                    "progress": {"lakelight_lily": 59},
                },
            ).json()
            b_done = tc.post(
                "/api/planner/builds",
                json={
                    "character_key": "furina",
                    "current_level": 80,
                    "current_ascended": False,
                    "target_level": 90,
                    "progress": {"lakelight_lily": 10},
                },
            ).json()
            tc.patch(f"/api/planner/builds/{b_done['id']}", json={"completed": True})

            # 404 checks
            assert tc.get("/api/map/materials/nonexistent_mat").status_code == 404
            assert (
                tc.post(
                    "/api/map/materials/lakelight_lily/nodes/missing_node/collect"
                ).status_code
                == 404
            )

            # Boss alias normalization via HTTP + HTTP collect/uncollect roundtrip
            tulpa_overlay = tc.get("/api/map/materials/hydro_tulpa").json()
            assert tulpa_overlay["material_key"] == "water_that_failed_to_transcend"
            assert tulpa_overlay["respawn_seconds"] == 180
            tulpa_node_id = tulpa_overlay["nodes"][0]["node_id"]

            c_http = tc.post(
                f"/api/map/materials/hydro_tulpa/nodes/{tulpa_node_id}/collect"
            )
            assert c_http.status_code == 200
            assert c_http.json()["node"]["collected"] is True
            assert c_http.json()["timer"]["material_key"] == "water_that_failed_to_transcend"

            u_http = tc.post(
                f"/api/map/materials/hydro_tulpa/nodes/{tulpa_node_id}/uncollect"
            )
            assert u_http.status_code == 200
            assert u_http.json()["node"]["collected"] is False
            assert u_http.json()["timer"] is None

        # Use direct async service calls with deterministic clock to test +48h / partial expiry
        db2 = Database(db_path)
        conn2 = await db2.connect()
        try:
            overlay0 = await spawns_service.get_material_overlay(conn2, "lakelight_lily", now=now0)
            n1 = overlay0.nodes[0].node_id
            n2 = overlay0.nodes[1].node_id
            n3 = overlay0.nodes[2].node_id

            # Collect node 1 at t=0 -> build progress 59 -> 60, timer starts at t=0
            r1 = await spawns_service.collect_material_node(
                conn2, "lakelight_lily", n1, now=now0
            )
            assert r1.already_collected is False
            assert r1.updated_build_ids == [b_active["id"]]
            assert r1.timer is not None
            assert r1.timer.material_key == "lakelight_lily"
            assert r1.timer.harvested_count == 1
            assert r1.timer.started_at == now0
            assert r1.timer.expires_at == now0 + timedelta(seconds=172800)

            # Double-collect node 1 -> idempotent, no build update, harvested_count stays 1
            r1_dup = await spawns_service.collect_material_node(
                conn2, "lakelight_lily", n1, now=now0 + timedelta(seconds=10)
            )
            assert r1_dup.already_collected is True
            assert r1_dup.updated_build_ids == []
            assert r1_dup.timer is not None and r1_dup.timer.harvested_count == 1

            # Collect node 2 at t=+60s -> active build already at 60/60 so NOT incremented to 61!
            t_n2 = now0 + timedelta(seconds=60)
            r2 = await spawns_service.collect_material_node(
                conn2, "lakelight_lily", n2, now=t_n2
            )
            assert r2.updated_build_ids == []
            assert r2.timer is not None
            assert r2.timer.harvested_count == 2
            assert r2.timer.started_at == now0  # still FIRST harvested node!
            assert r2.timer.expires_at == now0 + timedelta(seconds=172800)

            # Collect node 3 at t=+120s
            t_n3 = now0 + timedelta(seconds=120)
            r3 = await spawns_service.collect_material_node(
                conn2, "lakelight_lily", n3, now=t_n3
            )
            assert r3.timer is not None
            assert r3.timer.harvested_count == 3
            assert r3.timer.started_at == now0

            # Verify single grouped row in respawn_timers
            async with conn2.execute(
                "SELECT COUNT(*) FROM respawn_timers WHERE material_key = 'lakelight_lily'"
            ) as cur:
                count_row = await cur.fetchone()
                assert count_row is not None and count_row[0] == 1

            # Partial expiry: advance to t = +48h + 10s (n1 expired, n2 & n3 still active!)
            t_partial = now0 + timedelta(seconds=172800 + 10)
            overlay_partial = await spawns_service.get_material_overlay(
                conn2, "lakelight_lily", now=t_partial
            )
            assert overlay_partial.collected_count == 2
            assert overlay_partial.remaining_count == overlay0.total_count - 2
            assert overlay_partial.active_timer is not None
            assert overlay_partial.active_timer.harvested_count == 2
            assert overlay_partial.active_timer.started_at == t_n2
            assert overlay_partial.active_timer.expires_at == t_n2 + timedelta(seconds=172800)

            # Uncollect n2 -> n2 did NOT credit b_active (already at 60/60), so b_active stays 60;
            # timer advances to n3
            un_r2 = await spawns_service.uncollect_material_node(
                conn2, "lakelight_lily", n2, now=t_partial
            )
            assert un_r2.updated_build_ids == []
            assert un_r2.timer is not None
            assert un_r2.timer.harvested_count == 1
            assert un_r2.timer.started_at == t_n3

            # Uncollect n3 -> COUNT(*) == 0 -> grouped timer deleted, b_active still 60
            un_r3 = await spawns_service.uncollect_material_node(
                conn2, "lakelight_lily", n3, now=t_partial
            )
            assert un_r3.updated_build_ids == []
            assert un_r3.timer is None
            assert un_r3.overlay.active_timer is None
            async with conn2.execute(
                "SELECT COUNT(*) FROM respawn_timers WHERE material_key = 'lakelight_lily'"
            ) as cur:
                count_row2 = await cur.fetchone()
                assert count_row2 is not None and count_row2[0] == 0

            # World boss +3m respawn and full expiry
            tulpa_r = await spawns_service.collect_material_node(
                conn2,
                "hydro_tulpa",
                tulpa_node_id,
                now=now0,
            )
            assert tulpa_r.timer is not None
            assert tulpa_r.timer.category == "world_boss"
            assert tulpa_r.timer.duration_seconds == 180
            assert tulpa_r.timer.expires_at == now0 + timedelta(seconds=180)

            tulpa_expired = await spawns_service.get_material_overlay(
                conn2,
                "hydro_tulpa",
                now=now0 + timedelta(seconds=180),
            )
            assert tulpa_expired.collected_count == 0
            assert tulpa_expired.remaining_count == tulpa_expired.total_count
            assert tulpa_expired.active_timer is None
        finally:
            await db2.close()

        # Verify map_pins untouched and completed build untouched
        with TestClient(
            app,
            base_url="http://127.0.0.1:8000",
            headers={"X-Genshin-Companion-Action": "api"},
        ) as tc_after:
            assert tc_after.get("/api/map/pins").json() == initial_pins
            builds_after = {b["id"]: b for b in tc_after.get("/api/planner/builds").json()}
            active_mats = {m["key"]: m for m in builds_after[b_active["id"]]["core_materials"]}
            done_mats = {m["key"]: m for m in builds_after[b_done["id"]]["core_materials"]}
            assert active_mats["lakelight_lily"]["owned"] == 60
            assert done_mats["lakelight_lily"]["owned"] == 10

            # Manual timer preserves M1 defaults
            manual_t = tc_after.post(
                "/api/timers",
                json={"label": "Manual Cor Lapis", "category": "local_specialty"},
            )
            assert manual_t.status_code == 201
            assert manual_t.json()["material_key"] is None
            assert manual_t.json()["harvested_count"] == 1
    finally:
        await db.close()
