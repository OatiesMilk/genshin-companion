from __future__ import annotations

import asyncio
import json
import logging
from datetime import UTC, datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import genshin
import httpx
import pytest

from app.config import DATA_DIR, Settings
from app.main import create_app
from app.services.hoyolab import HoyolabService
from app.services.schedule import compute_server_schedule

ASIA_TZ = timezone(timedelta(hours=8))


class FakeClock:
    def __init__(self, initial: datetime) -> None:
        self.now = initial

    def __call__(self) -> datetime:
        return self.now

    def advance(self, seconds: int) -> None:
        self.now = self.now + timedelta(seconds=seconds)


def test_sanitize_text_redacts_quoted_and_dict_cookie_values() -> None:
    """Regression test: quoted or JSON/dict cookie values must never leak in logs."""
    settings = Settings(MOCK_MODE=False, HOYOLAB_LTUID="123", HOYOLAB_LTOKEN="primary_tok")
    raw = (
        'Auth error: ltoken="QUOTED_SECRET_1", '
        "ltoken_v2='QUOTED_SECRET_2', "
        "cookie_token='QUOTED_SECRET_3', "
        '{"ltmid_v2": "JSON_SECRET_4"}'
    )
    sanitized = settings.sanitize_text(raw)
    assert "QUOTED_SECRET_1" not in sanitized
    assert "QUOTED_SECRET_2" not in sanitized
    assert "QUOTED_SECRET_3" not in sanitized
    assert "JSON_SECRET_4" not in sanitized


async def test_live_mode_http_concurrent_refresh_and_ttl_clamping(
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture,
) -> None:
    clock = FakeClock(datetime(2026, 12, 8, 10, 0, 0, tzinfo=UTC))
    notes_calls = 0

    class MockGenshinClient:
        def __init__(self, cookies: dict[str, str], **kwargs: object) -> None:
            self.cookies = cookies

        async def get_game_accounts(self) -> list[SimpleNamespace]:
            return [SimpleNamespace(game_biz="hk4e_global", uid=800999111)]

        async def get_genshin_notes(self, uid: int, *, autoauth: bool = True) -> SimpleNamespace:
            assert autoauth is False
            nonlocal notes_calls
            notes_calls += 1
            await asyncio.sleep(0.02)
            return SimpleNamespace(
                current_resin=215,
                max_resin=200,
                remaining_resin_recovery_time=timedelta(0),
                completed_commissions=4,
                max_commissions=4,
                claimed_commission_reward=True,
                current_realm_currency=2400,
                max_realm_currency=2400,
                remaining_transformer_recovery_time=None,
                expeditions=[
                    SimpleNamespace(
                        icon="https://enka.network/ui/UI_AvatarIcon_Side_Yelan.png",
                        status="Ongoing",
                        remaining_time=timedelta(seconds=3600),
                    )
                ],
            )

    low_ttl = Settings(
        MOCK_MODE=False,
        HOYOLAB_LTUID="1001",
        HOYOLAB_LTOKEN="secret_token_a",
        HOYOLAB_CACHE_TTL_SECONDS=10,
        DATABASE_PATH=str(tmp_path / "live_concurrent.db"),
    )
    high_ttl = Settings(
        MOCK_MODE=False,
        HOYOLAB_LTUID="1001",
        HOYOLAB_LTOKEN="secret_token_a",
        HOYOLAB_CACHE_TTL_SECONDS=9999,
        DATABASE_PATH=str(tmp_path / "live_high_ttl.db"),
    )
    assert low_ttl.effective_cache_ttl_seconds == 300
    assert high_ttl.effective_cache_ttl_seconds == 600

    with patch.object(genshin, "Client", MockGenshinClient):
        service = HoyolabService(low_ttl, clock=clock)
        app = create_app(low_ttl, hoyolab_service=service)

        async with app.router.lifespan_context(app), httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url="http://127.0.0.1:8000", headers={"X-Genshin-Companion-Action": "api"},
        ) as client:
            responses = await asyncio.gather(
                *(client.get("/api/notes?refresh=true") for _ in range(10))
            )
            assert all(r.status_code == 200 for r in responses)
            assert notes_calls == 1
            body = responses[0].json()
            assert body["current_resin"] == 215
            assert body["resin_recovery_seconds"] == 0
            assert body["parametric_transformer_ready"] is True
            assert body["parametric_transformer_recovery_seconds"] == 0
            assert body["expeditions"][0]["character_name"] == "Yelan"

            clock.advance(299)
            responses2 = await asyncio.gather(
                *(client.get("/api/notes?refresh=true") for _ in range(10))
            )
            assert all(r.status_code == 200 for r in responses2)
            assert notes_calls == 1

            clock.advance(1)
            responses3 = await asyncio.gather(
                *(client.get("/api/notes?refresh=true") for _ in range(10))
            )
            assert all(r.status_code == 200 for r in responses3)
            assert notes_calls == 2

        # Verify upper clamp (9999 -> 600s)
        notes_calls = 0
        service_high = HoyolabService(high_ttl, clock=clock)
        await service_high.get_notes(refresh=False)
        clock.advance(599)
        _, did_ref_599 = await service_high.get_notes(refresh=False)
        assert did_ref_599 is False
        assert notes_calls == 1
        clock.advance(1)
        _, did_ref_600 = await service_high.get_notes(refresh=False)
        assert did_ref_600 is True
        assert notes_calls == 2


async def test_live_mode_503_and_logs_redact_unquoted_cookie(
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture,
) -> None:
    secret = "SECRET_COOKIE_XYZ"

    class ExplodingClient:
        def __init__(self, cookies: dict[str, str], **kwargs: object) -> None:
            pass

        async def get_genshin_notes(self, uid: int) -> object:
            raise RuntimeError(f"Upstream rejected ltoken={secret}")

    settings = Settings(
        MOCK_MODE=False,
        HOYOLAB_LTUID="123",
        HOYOLAB_LTOKEN=secret,
        GENSHIN_UID=800999111,
        DATABASE_PATH=str(tmp_path / "live_err.db"),
    )
    with patch.object(genshin, "Client", ExplodingClient):
        service = HoyolabService(settings)
        app = create_app(settings, hoyolab_service=service)
        with caplog.at_level(logging.DEBUG):
            async with app.router.lifespan_context(app), httpx.AsyncClient(
                transport=httpx.ASGITransport(app=app),
                base_url="http://127.0.0.1:8000", headers={"X-Genshin-Companion-Action": "api"},
            ) as client:
                res = await client.get("/api/notes")
        assert res.status_code == 503
        assert secret not in res.text
        assert secret not in caplog.text


def test_asia_schedule_sunday_and_year_end_rollover() -> None:
    # Sunday 04:00:00 UTC+8
    sun_0400 = datetime(2026, 12, 6, 4, 0, 0, tzinfo=ASIA_TZ)
    s_sun = compute_server_schedule(sun_0400)
    assert s_sun.server_day == "Sunday"
    assert s_sun.is_sunday_all_open is True
    assert s_sun.daily_reset_in_seconds == 86400
    assert s_sun.weekly_reset_in_seconds == 86400
    assert s_sun.next_weekly_reset_at == datetime(2026, 12, 6, 20, 0, 0, tzinfo=UTC)

    # Year-end rollover: 2026-12-31 23:59:59 UTC+8 (Thursday)
    nye = datetime(2026, 12, 31, 23, 59, 59, tzinfo=ASIA_TZ)
    s_nye = compute_server_schedule(nye)
    assert s_nye.server_day == "Thursday"
    assert s_nye.is_sunday_all_open is False
    assert s_nye.next_daily_reset_at == datetime(2026, 12, 31, 20, 0, 0, tzinfo=UTC)
    assert s_nye.daily_reset_in_seconds == 4 * 3600 + 1
    assert s_nye.next_weekly_reset_at == datetime(2027, 1, 3, 20, 0, 0, tzinfo=UTC)


async def test_input_boundary_fuzzing_and_sqlite_concurrency_and_restart(tmp_path: Path) -> None:
    db_path = tmp_path / "fuzz_and_persist.db"
    app = create_app(Settings(MOCK_MODE=True, DATABASE_PATH=str(db_path)))

    async with app.router.lifespan_context(app), httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app),
        base_url="http://127.0.0.1:8000", headers={"X-Genshin-Companion-Action": "api"},
    ) as client:
        for bad_goal in (
            {
                "goal_type": "character",
                "target_name": "Furina",
                "material_name": "Justice",
                "domain_name": "Pale Forgotten Glory",
                "open_days": [],
            },
            {
                "goal_type": "character",
                "target_name": "Furina",
                "material_name": "Justice",
                "domain_name": "Pale Forgotten Glory",
                "open_days": ["Tuesday"],
                "priority": 0,
            },
            {
                "goal_type": "character",
                "target_name": "Furina",
                "material_name": "Justice",
                "domain_name": "Pale Forgotten Glory",
                "open_days": ["Tuesday"],
                "priority": 6,
            },
            {
                "goal_type": "character",
                "target_name": "Furina",
                "material_name": "Justice",
                "domain_name": "Pale Forgotten Glory",
                "open_days": ["Tuesday"],
                "target_count": 0,
            },
        ):
            assert (await client.post("/api/planner/goals", json=bad_goal)).status_code == 422

        for bad_timer in (
            {"label": "Custom no dur", "category": "custom"},
            {"label": "Custom zero", "category": "custom", "duration_seconds": 0},
            {"label": "Custom over max", "category": "custom", "duration_seconds": 604801},
        ):
            assert (await client.post("/api/timers", json=bad_timer)).status_code == 422

        goal_posts = await asyncio.gather(
            *(
                client.post(
                    "/api/planner/goals",
                    json={
                        "goal_type": "character",
                        "target_name": f"Char_{i}",
                        "material_name": f"Mat_{i}",
                        "domain_name": "Forsaken Rift",
                        "open_days": ["Monday", "Thursday", "Sunday"],
                        "target_count": 10,
                        "priority": (i % 5) + 1,
                    },
                )
                for i in range(20)
            )
        )
        assert all(r.status_code == 201 for r in goal_posts)
        for i, r in enumerate(goal_posts):
            assert r.json()["target_name"] == f"Char_{i}"

        created_ids = [r.json()["id"] for r in goal_posts]
        mixed = await asyncio.gather(
            *(
                [
                    client.patch(
                        f"/api/planner/goals/{gid}",
                        json={"current_count": 5, "completed": True},
                    )
                    for gid in created_ids[:10]
                ]
                + [client.delete(f"/api/planner/goals/{gid}") for gid in created_ids[10:]]
                + [
                    client.post(
                        "/api/timers",
                        json={
                            "label": f"Timer_{i}",
                            "category": "custom",
                            "duration_seconds": 60 + i,
                        },
                    )
                    for i in range(5)
                ]
            )
        )
        assert all(r.status_code in (200, 201, 204) for r in mixed)

    # Re-open new app against same SQLite DB to verify persistence across restarts
    app2 = create_app(Settings(MOCK_MODE=True, DATABASE_PATH=str(db_path)))
    async with app2.router.lifespan_context(app2), httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app2),
        base_url="http://127.0.0.1:8000", headers={"X-Genshin-Companion-Action": "api"},
    ) as client2:
        goals_after = (await client2.get("/api/planner/goals")).json()
        timers_after = (await client2.get("/api/timers")).json()
        assert len(goals_after) == 10
        assert all(g["completed"] is True and g["current_count"] == 5 for g in goals_after)
        assert len(timers_after) == 5


def test_static_datasets_material_and_preset_integrity() -> None:
    domains = json.loads((DATA_DIR / "domains.json").read_text(encoding="utf-8"))
    characters = json.loads((DATA_DIR / "characters.json").read_text(encoding="utf-8"))
    weapons = json.loads((DATA_DIR / "weapons.json").read_text(encoding="utf-8"))
    presets = json.loads((DATA_DIR / "timer_presets.json").read_text(encoding="utf-8"))

    talent_domains = [d for d in domains if d["category"] == "talent"]
    weapon_domains = [d for d in domains if d["category"] == "weapon"]
    assert len(talent_domains) == 24
    assert len(weapon_domains) == 24

    for ch in characters:
        match = next(
            d for d in talent_domains
            if d["domain_name"] == ch["domain_name"] and d["series_name"] == ch["talent_series"]
        )
        assert ch["material_name"] in match["materials"]
        assert ch["open_days"] == match["schedule_days"]

    for wp in weapons:
        match = next(
            d for d in weapon_domains
            if d["domain_name"] == wp["domain_name"] and d["series_name"] == wp["material_series"]
        )
        assert wp["material_name"] in match["materials"]
        assert wp["open_days"] == match["schedule_days"]

    specialties = [p for p in presets if p["category"] == "local_specialty"]
    bosses = [p for p in presets if p["category"] == "world_boss"]
    assert len(specialties) >= 6
    assert len(bosses) >= 6
    assert all(p["duration_seconds"] == 172800 for p in specialties)
    assert all(p["duration_seconds"] == 180 for p in bosses)
