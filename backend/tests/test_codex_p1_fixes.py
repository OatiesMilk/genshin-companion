from __future__ import annotations

from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from app.config import Settings
from app.main import create_app
from app.services.hoyolab import HoyolabService, HoyolabUpstreamError
from app.services.schedule import compute_server_schedule


@pytest.mark.asyncio
async def test_live_notes_passes_autoauth_false() -> None:
    calls: list[dict] = []

    class FakeClient:
        async def get_genshin_notes(self, uid: int, **kwargs) -> SimpleNamespace:
            calls.append({"uid": uid, "kwargs": kwargs})
            return SimpleNamespace(
                current_resin=120,
                max_resin=200,
                remaining_resin_recovery_time=timedelta(hours=10),
                completed_commissions=2,
                max_commissions=4,
                claimed_commission_reward=False,
                current_realm_currency=500,
                max_realm_currency=2400,
                remaining_transformer_recovery_time=timedelta(days=2),
                expeditions=[],
            )

    settings = Settings(
        MOCK_MODE=False,
        HOYOLAB_LTUID="12345",
        HOYOLAB_LTOKEN="secret_token_value",
        GENSHIN_UID=800000001,
    )
    service = HoyolabService(settings, client_factory=lambda _cookies: FakeClient())
    notes, refreshed = await service.get_notes()

    assert refreshed is True
    assert notes.current_resin == 120
    assert len(calls) == 1
    assert calls[0]["uid"] == 800000001
    assert calls[0]["kwargs"].get("autoauth") is False


@pytest.mark.asyncio
async def test_live_notes_enforces_cooldown_after_failed_request() -> None:
    now_box = [datetime(2026, 12, 8, 12, 0, 0, tzinfo=UTC)]
    attempt_count = 0

    class FailingClient:
        async def get_genshin_notes(self, uid: int, **kwargs) -> SimpleNamespace:
            nonlocal attempt_count
            attempt_count += 1
            raise RuntimeError("Upstream 500")

    settings = Settings(
        MOCK_MODE=False,
        HOYOLAB_LTUID="12345",
        HOYOLAB_LTOKEN="secret_token_value",
        GENSHIN_UID=800000001,
    )
    service = HoyolabService(
        settings,
        client_factory=lambda _cookies: FailingClient(),
        clock=lambda: now_box[0],
    )

    with pytest.raises(HoyolabUpstreamError):
        await service.get_notes()
    assert attempt_count == 1

    # 60 seconds later: still within 300s cooldown -> must NOT hit upstream again
    now_box[0] = now_box[0] + timedelta(seconds=60)
    with pytest.raises(HoyolabUpstreamError):
        await service.get_notes(refresh=True)
    assert attempt_count == 1

    # 301 seconds after first attempt -> allowed to retry once
    now_box[0] = now_box[0] + timedelta(seconds=241)
    with pytest.raises(HoyolabUpstreamError):
        await service.get_notes()
    assert attempt_count == 2


def test_websocket_rejects_untrusted_origin_and_accepts_trusted_origin(tmp_path) -> None:
    settings = Settings(
        MOCK_MODE=True,
        DATABASE_PATH=str(tmp_path / "ws_origin.db"),
        CORS_ORIGINS="http://localhost:5173,http://127.0.0.1:5173",
    )
    app = create_app(settings=settings)

    with TestClient(
        app,
        base_url="http://127.0.0.1:8000",
        headers={"X-Genshin-Companion-Action": "api"},
    ) as client:
        with (
            pytest.raises(WebSocketDisconnect) as exc_info,
            client.websocket_connect("ws://127.0.0.1:8000/ws", headers={"Origin": "https://evil.example"}),
        ):
            pass
        assert exc_info.value.code == 1008

        with client.websocket_connect(
            "ws://127.0.0.1:8000/ws",
            headers={"Origin": "http://localhost:5173"},
        ) as ws:
            msg = ws.receive_json()
            assert msg["type"] == "notes_update"


def test_schedule_calculates_resets_for_player_server_region() -> None:
    # 2026-12-08 02:00 UTC:
    # - Asia (UTC+8): 10:00 Tue -> Tue, next daily reset 2026-12-08 20:00 UTC
    # - Europe (UTC+1): 03:00 Tue (<04:00) -> Mon, next daily reset 2026-12-08 03:00 UTC
    # - America (UTC-5): 21:00 Mon -> Mon, next daily reset 2026-12-08 09:00 UTC
    utc_now = datetime(2026, 12, 8, 2, 0, 0, tzinfo=UTC)

    asia = compute_server_schedule(utc_now, server_region="asia")
    assert asia.server_timezone == "UTC+8"
    assert asia.server_day == "Tuesday"
    assert asia.next_daily_reset_at == datetime(2026, 12, 8, 20, 0, 0, tzinfo=UTC)

    europe = compute_server_schedule(utc_now, server_region="europe")
    assert europe.server_timezone == "UTC+1"
    assert europe.server_day == "Monday"
    assert europe.next_daily_reset_at == datetime(2026, 12, 8, 3, 0, 0, tzinfo=UTC)

    america = compute_server_schedule(utc_now, server_region="america")
    assert america.server_timezone == "UTC-5"
    assert america.server_day == "Monday"
    assert america.next_daily_reset_at == datetime(2026, 12, 8, 9, 0, 0, tzinfo=UTC)

    # UID prefix inference when SERVER_REGION is omitted
    assert Settings(GENSHIN_UID=612345678, SERVER_REGION="").resolved_server_region == "america"
    assert Settings(GENSHIN_UID=712345678, SERVER_REGION="").resolved_server_region == "europe"
    assert Settings(GENSHIN_UID=812345678, SERVER_REGION="").resolved_server_region == "asia"
    assert (
        Settings(GENSHIN_UID=812345678, SERVER_REGION="europe").resolved_server_region
        == "europe"
    )


@pytest.mark.parametrize(
    ("region", "expected_tz"),
    [
        ("asia", "UTC+8"),
        ("america", "UTC-5"),
        ("europe", "UTC+1"),
        ("tw_hk_mo", "UTC+8"),
    ],
)
def test_planner_today_endpoint_all_four_server_regions(
    tmp_path, region: str, expected_tz: str
) -> None:
    settings = Settings(
        MOCK_MODE=True,
        SERVER_REGION=region,
        DATABASE_PATH=str(tmp_path / f"planner_{region}.db"),
    )
    app = create_app(settings=settings)
    with TestClient(
        app,
        base_url="http://127.0.0.1:8000",
        headers={"X-Genshin-Companion-Action": "api"},
    ) as client:
        resp = client.get("/api/planner/today")
        assert resp.status_code == 200
        body = resp.json()
        assert body["server_timezone"] == expected_tz
        assert body["open_domains"]

