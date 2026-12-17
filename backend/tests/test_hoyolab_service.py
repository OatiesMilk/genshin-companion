from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest

from app.config import Settings
from app.services.hoyolab import (
    HoyolabConfigError,
    HoyolabService,
    HoyolabUpstreamError,
)


class FakeClock:
    def __init__(self, initial: datetime) -> None:
        self.now = initial

    def __call__(self) -> datetime:
        return self.now

    def advance(self, seconds: int) -> None:
        self.now = self.now + timedelta(seconds=seconds)


async def test_mock_mode_advances_smoothly_with_wall_clock() -> None:
    clock = FakeClock(datetime(2026, 12, 8, 10, 0, 0, tzinfo=UTC))
    service = HoyolabService(Settings(MOCK_MODE=True), clock=clock)

    first, _ = await service.get_notes()
    assert first.is_mock is True
    assert first.current_resin == 142
    assert first.resin_recovery_seconds == 27840

    # Advance 16 minutes (960s -> +2 resin)
    clock.advance(960)
    second, _ = await service.get_notes()
    assert second.current_resin == 144
    assert second.resin_recovery_seconds == 27840 - 960
    assert second.parametric_transformer_recovery_seconds == 175320 - 960
    assert second.expeditions[0].remaining_seconds == 14400 - 960
    assert second.expeditions[1].status == "Finished"
    assert second.expeditions[1].remaining_seconds == 0

    # Advance past full resin & expedition completion
    clock.advance(30000)
    third, _ = await service.get_notes()
    assert third.current_resin == 200
    assert third.resin_recovery_seconds == 0
    assert third.expeditions[0].status == "Finished"
    assert third.expeditions[0].remaining_seconds == 0


async def test_live_mode_missing_cookies_raises_config_error() -> None:
    service = HoyolabService(Settings(MOCK_MODE=False))
    with pytest.raises(HoyolabConfigError) as exc_info:
        await service.get_notes()
    assert "HoYoLAB cookies are not configured" in str(exc_info.value)


async def test_live_mode_auto_resolves_uid_and_maps_defensive_fields() -> None:
    clock = FakeClock(datetime(2026, 12, 8, 10, 0, 0, tzinfo=UTC))
    calls = {"accounts": 0, "notes": 0, "cookies": None}

    class FakeClient:
        async def get_game_accounts(self):
            calls["accounts"] += 1
            return [
                SimpleNamespace(game_biz="hkrpg_global", uid=700000001),
                SimpleNamespace(game_biz="hk4e_global", uid=800123456),
            ]

        async def get_genshin_notes(self, uid: int, *, autoauth: bool = True):
            assert autoauth is False
            calls["notes"] += 1
            assert uid == 800123456
            return SimpleNamespace(
                current_resin=120,
                max_resin=200,
                remaining_resin_recovery_time=timedelta(seconds=38400),
                completed_commissions=4,
                max_commissions=4,
                claimed_commission_reward=True,
                current_realm_currency=1200,
                max_realm_currency=2400,
                remaining_transformer_recovery_time=None,
                transformer_recovery_time=timedelta(seconds=3600),
                expeditions=[
                    SimpleNamespace(
                        character_icon="https://enka.network/ui/UI_AvatarIcon_Side_Hu_Tao.png",
                        status="Ongoing",
                        remaining_time=timedelta(seconds=1800),
                    ),
                    SimpleNamespace(
                        character_icon="",
                        status="Finished",
                        remaining_time=timedelta(seconds=0),
                    ),
                ],
            )

    def factory(cookies: dict[str, str]):
        calls["cookies"] = cookies
        return FakeClient()

    settings = Settings(
        MOCK_MODE=False,
        HOYOLAB_LTUID="111222",
        HOYOLAB_LTOKEN="secret_legacy_token",
    )
    service = HoyolabService(settings, client_factory=factory, clock=clock)

    notes, did_refresh = await service.get_notes()
    assert did_refresh is True
    assert calls["accounts"] == 1
    assert calls["notes"] == 1
    assert calls["cookies"] == {"ltuid": "111222", "ltoken": "secret_legacy_token"}
    assert notes.is_mock is False
    assert notes.stale is False
    assert notes.parametric_transformer_ready is False
    assert notes.parametric_transformer_recovery_seconds == 3600
    assert notes.expeditions[0].character_name == "Hu Tao"
    assert notes.expeditions[1].character_name == "Expedition #2"
    assert notes.expeditions[1].status == "Finished"


async def test_live_mode_single_flight_lock_and_polite_refresh() -> None:
    clock = FakeClock(datetime(2026, 12, 8, 10, 0, 0, tzinfo=UTC))
    notes_calls = 0

    class SlowFakeClient:
        async def get_genshin_notes(self, uid: int, *, autoauth: bool = True):
            assert autoauth is False
            nonlocal notes_calls
            notes_calls += 1
            await asyncio.sleep(0.02)
            return SimpleNamespace(
                current_resin=150,
                max_resin=200,
                remaining_resin_recovery_time=timedelta(seconds=24000),
                completed_commissions=2,
                max_commissions=4,
                claimed_commission_reward=False,
                current_realm_currency=900,
                max_realm_currency=2400,
                remaining_transformer_recovery_time=None,
                expeditions=[],
            )

    settings = Settings(
        MOCK_MODE=False,
        HOYOLAB_LTUID_V2="999",
        HOYOLAB_LTOKEN_V2="v2tok",
        HOYOLAB_LTMID_V2="v2mid",
        GENSHIN_UID=812345678,
        HOYOLAB_CACHE_TTL_SECONDS=50,  # Clamped to 300 in live mode
    )
    service = HoyolabService(settings, client_factory=lambda _: SlowFakeClient(), clock=clock)

    # 10 concurrent callers should trigger only 1 upstream call
    results = await asyncio.gather(*(service.get_notes() for _ in range(10)))
    assert notes_calls == 1
    assert all(r[0].current_resin == 150 for r in results)

    # Even refresh=True within 299s must NOT call HoYoLAB again
    clock.advance(299)
    cached, did_refresh = await service.get_notes(refresh=True)
    assert did_refresh is False
    assert notes_calls == 1
    assert cached.current_resin == 150

    # At 300s, refresh=True is allowed
    clock.advance(1)
    refreshed, did_refresh2 = await service.get_notes(refresh=True)
    assert did_refresh2 is True
    assert notes_calls == 2
    assert refreshed.parametric_transformer_ready is True
    assert refreshed.parametric_transformer_recovery_seconds == 0


async def test_live_mode_upstream_error_returns_stale_cache_or_503_without_leaking_secret() -> None:
    clock = FakeClock(datetime(2026, 12, 8, 10, 0, 0, tzinfo=UTC))
    secret = "very_secret_cookie_value_42"
    should_fail = False

    class FlakyClient:
        async def get_genshin_notes(self, uid: int, *, autoauth: bool = True):
            assert autoauth is False
            if should_fail:
                raise RuntimeError(f"Auth error with ltoken_v2={secret}")
            return SimpleNamespace(
                current_resin=100,
                max_resin=200,
                remaining_resin_recovery_time=timedelta(seconds=48000),
                completed_commissions=1,
                max_commissions=4,
                claimed_commission_reward=False,
                current_realm_currency=500,
                max_realm_currency=2400,
                remaining_transformer_recovery_time=timedelta(seconds=1000),
                expeditions=[],
            )

    settings = Settings(
        MOCK_MODE=False,
        HOYOLAB_LTUID_V2="555",
        HOYOLAB_LTOKEN_V2=secret,
        GENSHIN_UID=812345678,
    )
    service = HoyolabService(settings, client_factory=lambda _: FlakyClient(), clock=clock)

    # Without cache, failure raises HoyolabUpstreamError with sanitized message
    should_fail = True
    with pytest.raises(HoyolabUpstreamError) as exc_info:
        await service.get_notes()
    assert secret not in str(exc_info.value)

    # Advance past the 300s failure cooldown, populate cache, then fail after TTL
    # expires -> returns stale cached notes
    clock.advance(301)
    should_fail = False
    ok_notes, _ = await service.get_notes()
    assert ok_notes.stale is False

    clock.advance(301)
    should_fail = True
    stale_notes, did_refresh = await service.get_notes(refresh=True)
    assert did_refresh is False
    assert stale_notes.stale is True
    assert stale_notes.current_resin == 100


def test_expedition_hash_icon_falls_back_to_expedition_index() -> None:
    from app.services.hoyolab import _extract_character_name_from_icon

    # HoYoLAB v2 MD5/hex hash URLs must never display as character names
    hash_url = "https://act-webstatic.hoyoverse.com/hk4e/e20200928calculate/db95c5527a3b0f1a59743180e531be63.png"
    assert _extract_character_name_from_icon(hash_url, 2) == "Expedition #2"
    assert (
        _extract_character_name_from_icon(
            "https://enka.network/ui/UI_AvatarIcon_Side_Hu_Tao.png", 1
        )
        == "Hu Tao"
    )
    assert (
        _extract_character_name_from_icon(
            "https://enka.network/ui/UI_AvatarIcon_Side_PlayerBoy.png", 3
        )
        == "Traveler"
    )


async def test_roster_error_is_generic_and_expedition_icon_is_cdn_allowlisted() -> None:
    """P2-1 & P2-3 regression: roster errors never leak raw exceptions and exp.icon is validated."""
    from datetime import UTC, datetime, timedelta
    from types import SimpleNamespace

    from app.config import Settings
    from app.services.hoyolab import HoyolabService

    class FailingRosterClient:
        async def get_game_accounts(self):
            raise RuntimeError("upstream raw trace with secret-ish internal details")

    service_err = HoyolabService(
        Settings(
            MOCK_MODE=False,
            HOYOLAB_LTUID="111222",
            HOYOLAB_LTOKEN="secret_tok",
        ),
        client_factory=lambda _c: FailingRosterClient(),
    )
    roster = await service_err.get_roster(refresh=True)
    assert roster.error == "Unable to fetch HoYoLAB character roster right now."
    assert "secret-ish" not in (roster.error or "")

    now = datetime(2026, 12, 16, tzinfo=UTC)
    raw_notes = SimpleNamespace(
        current_resin=100,
        max_resin=200,
        remaining_resin_recovery_time=timedelta(0),
        completed_commissions=4,
        max_commissions=4,
        claimed_commission_reward=True,
        current_realm_currency=1000,
        max_realm_currency=2400,
        remaining_transformer_recovery_time=timedelta(0),
        expeditions=[
            SimpleNamespace(
                character_icon="https://evil.example/tracker.png",
                character_name="Amber",
                status="Ongoing",
                remaining_time=timedelta(seconds=100),
            ),
            SimpleNamespace(
                character_icon="https://act-webstatic.hoyoverse.com/hk4e/UI_AvatarIcon_Kaeya.png",
                character_name="Kaeya",
                status="Ongoing",
                remaining_time=timedelta(seconds=200),
            ),
        ],
    )
    mapped = HoyolabService._map_genshin_notes(raw_notes, now)
    assert mapped.expeditions[0].icon is None
    assert (
        mapped.expeditions[1].icon
        == "https://act-webstatic.hoyoverse.com/hk4e/UI_AvatarIcon_Kaeya.png"
    )
