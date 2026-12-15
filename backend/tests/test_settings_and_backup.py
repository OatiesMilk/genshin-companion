"""Offline tests for Phase 4: In-App Settings (masked cookies) & 1-Click SQLite Backup/Restore."""

from __future__ import annotations

import asyncio
import logging
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr

from app.config import Settings
from app.db import Database
from app.main import create_app
from app.services import backup as backup_service


def _make_client(tmp_path: Path, **setting_overrides) -> tuple[TestClient, Path]:
    env_path = tmp_path / ".env"
    env_path.write_text(
        "# Existing user comment\n"
        "UNRELATED_CUSTOM_KEY=keep_me_intact\n"
        "MOCK_MODE=true\n"
        "SERVER_REGION=asia\n",
        encoding="utf-8",
    )
    settings = Settings(
        MOCK_MODE=True,
        DATABASE_PATH=str(tmp_path / "phase4_test.db"),
        ENABLE_HOTKEY=False,
        SERVER_REGION="asia",
        ARTIFACT_HOTKEY="F9",
        MONITOR_INDEX=1,
        **setting_overrides,
    )
    app = create_app(settings=settings)
    app.state.env_file_path = env_path
    return TestClient(app), env_path


def test_settings_get_never_leaks_raw_cookies_and_put_preserves_env(
    tmp_path: Path, caplog
) -> None:
    secret_ltuid = "987654321"
    secret_ltoken = "v2_super_secret_token_xyz_123"
    secret_ltmid = "mid_secret_abc_789"

    client, env_path = _make_client(
        tmp_path,
        HOYOLAB_LTUID_V2=SecretStr(secret_ltuid),
        HOYOLAB_LTOKEN_V2=SecretStr(secret_ltoken),
        HOYOLAB_LTMID_V2=SecretStr(secret_ltmid),
    )

    with caplog.at_level(logging.DEBUG), client:
        res = client.get("/api/settings")
        assert res.status_code == 200
        body = res.json()
        assert body["has_hoyolab_cookies"] is True
        assert body["server_region"] == "asia"
        assert body["artifact_hotkey"] == "F9"
        # Raw secrets MUST NEVER appear anywhere in GET response
        raw_text = res.text
        assert secret_ltuid not in raw_text
        assert secret_ltoken not in raw_text
        assert secret_ltmid not in raw_text

        # Update settings + write new cookies (with persist_cookies=True)
        new_token = "v2_brand_new_secret_token_999"
        put_res = client.put(
            "/api/settings",
            json={
                "server_region": "europe",
                "artifact_hotkey": "F10",
                "monitor_index": 2,
                "ltoken_v2": new_token,
                "persist_cookies": True,
            },
        )
        assert put_res.status_code == 200
        updated = put_res.json()
        assert updated["server_region"] == "europe"
        assert updated["artifact_hotkey"] == "F10"
        assert updated["monitor_index"] == 2
        assert updated["has_hoyolab_cookies"] is True
        assert updated["cookie_storage"] == "env"
        assert new_token not in put_res.text

        # Unrelated keys and comments in .env must be preserved
        env_contents = env_path.read_text(encoding="utf-8")
        assert "# Existing user comment" in env_contents
        assert "UNRELATED_CUSTOM_KEY=keep_me_intact" in env_contents
        assert "SERVER_REGION=europe" in env_contents
        assert "ARTIFACT_HOTKEY=F10" in env_contents
        assert f"HOYOLAB_LTOKEN_V2={new_token}" in env_contents

        # Secrets must never appear in logs
        assert secret_ltoken not in caplog.text
        assert new_token not in caplog.text


def test_backup_export_and_atomic_import_round_trips_all_8_tables(tmp_path: Path) -> None:
    client, _ = _make_client(tmp_path)

    with client:
        # Populate representative data across tables via existing APIs
        pin_res = client.post(
            "/api/map/pins",
            json={
                "title": "Backup Test Pin",
                "category": "custom",
                "region": "Mondstadt",
                "x": 123.0,
                "y": 456.0,
                "notes": "Keep me safe",
                "route_order": 1,
            },
        )
        assert pin_res.status_code == 201
        pin_id = pin_res.json()["id"]

        timer_res = client.post(
            "/api/timers",
            json={
                "label": "Backup Specialty Timer",
                "category": "local_specialty",
                "duration_seconds": 172800,
            },
        )
        assert timer_res.status_code == 201

        goal_res = client.post(
            "/api/planner/goals",
            json={
                "goal_type": "character",
                "target_name": "Bennett",
                "material_name": "Resistance",
                "domain_name": "Forsaken Rift",
                "open_days": ["Tuesday", "Friday", "Sunday"],
                "current_count": 3,
                "target_count": 12,
                "priority": 1,
            },
        )
        assert goal_res.status_code == 201

        # Export full backup
        exp_res = client.get("/api/backup/export")
        assert exp_res.status_code == 200
        backup = exp_res.json()
        assert backup["schema_version"] == 1
        expected_tables = {
            "map_pins",
            "exploration_node_states",
            "material_node_states",
            "farming_goals",
            "character_builds",
            "weapon_builds",
            "respawn_timers",
            "scanned_artifacts",
        }
        assert set(backup["tables"].keys()) == expected_tables
        assert any(p["title"] == "Backup Test Pin" for p in backup["tables"]["map_pins"])
        assert len(backup["tables"]["respawn_timers"]) >= 1
        assert len(backup["tables"]["farming_goals"]) >= 1

        # Delete the pin, then restore from backup
        del_res = client.delete(f"/api/map/pins/{pin_id}")
        assert del_res.status_code == 204
        pins_after_delete = client.get("/api/map/pins").json()
        assert all(p["title"] != "Backup Test Pin" for p in pins_after_delete)

        imp_res = client.post("/api/backup/import", json=backup)
        assert imp_res.status_code == 200
        imp_body = imp_res.json()
        assert imp_body["status"] == "restored"
        assert set(imp_body["restored_counts"].keys()) == expected_tables

        pins_restored = client.get("/api/map/pins").json()
        assert any(p["title"] == "Backup Test Pin" for p in pins_restored)

        # Malformed backup payload must return 422 and NOT corrupt existing data
        bad_res = client.post(
            "/api/backup/import",
            json={"schema_version": 999, "tables": {}},
        )
        assert bad_res.status_code == 422

        bad_col_res = client.post(
            "/api/backup/import",
            json={
                "schema_version": 1,
                "tables": {
                    **{t: [] for t in expected_tables},
                    "map_pins": [{"nonexistent_column": "boom"}],
                },
            },
        )
        assert bad_col_res.status_code == 422

        # Existing pin must still be intact after failed import attempts
        pins_still_intact = client.get("/api/map/pins").json()
        assert any(p["title"] == "Backup Test Pin" for p in pins_still_intact)


def test_settings_validation_422_never_echoes_raw_cookies(
    tmp_path: Path, caplog
) -> None:
    """P1 regression: malformed PUT /api/settings payloads must never echo cookie values in 422."""
    client, _ = _make_client(tmp_path)
    leaked_ltuid = 998877665
    leaked_ltoken = "v2_never_echo_this_secret_token_abc"

    with caplog.at_level(logging.DEBUG), client:
        # Case 1: numeric ltuid_v2 (type error)
        r1 = client.put("/api/settings", json={"ltuid_v2": leaked_ltuid})
        assert r1.status_code == 422
        assert str(leaked_ltuid) not in r1.text

        # Case 2: array containing ltoken_v2
        r2 = client.put("/api/settings", json={"ltoken_v2": [leaked_ltoken]})
        assert r2.status_code == 422
        assert leaked_ltoken not in r2.text

        # Case 3: whole-body array wrapping the settings object
        r3 = client.put(
            "/api/settings",
            json=[{"ltuid_v2": str(leaked_ltuid), "ltoken_v2": leaked_ltoken}],
        )
        assert r3.status_code == 422
        assert str(leaked_ltuid) not in r3.text
        assert leaked_ltoken not in r3.text

        assert str(leaked_ltuid) not in caplog.text
        assert leaked_ltoken not in caplog.text


def test_backup_import_rejects_boolean_schema_version_without_erasing_data(
    tmp_path: Path,
) -> None:
    """P1 regression: schema_version: true must return 422 and leave all 8 tables untouched."""
    client, _ = _make_client(tmp_path)
    expected_tables = list(backup_service.USER_BACKUP_TABLES)

    with client:
        before_pins = client.get("/api/map/pins").json()
        assert len(before_pins) > 0

        res = client.post(
            "/api/backup/import",
            json={
                "schema_version": True,
                "tables": {t: [] for t in expected_tables},
            },
        )
        assert res.status_code == 422

        # Also verify non-JSON / text/plain raw bytes body returns 422 (not 500)
        res_plain = client.post(
            "/api/backup/import",
            content='{"schema_version": true, "tables": {}}',
            headers={"Content-Type": "text/plain"},
        )
        assert res_plain.status_code == 422

        res_no_ct = client.post(
            "/api/backup/import",
            content=b'{"schema_version": true, "tables": {}}',
        )
        assert res_no_ct.status_code == 422

        after_pins = client.get("/api/map/pins").json()
        assert len(after_pins) == len(before_pins)


def test_backup_import_cancellation_rolls_back_open_transaction(tmp_path: Path) -> None:
    """P1 regression: asyncio.CancelledError mid-restore must roll back before releasing lock."""

    async def _run() -> None:
        db = Database(str(tmp_path / "cancel_test.db"))
        await db.connect()
        try:
            conn = db.connection
            await conn.execute(
                """
                INSERT INTO map_pins (
                    title, category, region, x, y, notes,
                    collected, is_custom, route_order, created_at, updated_at
                )
                VALUES ('Original Pin', 'custom', 'Mondstadt', 10.0, 20.0, '',
                        0, 1, NULL, '2026-12-15T00:00:00Z', '2026-12-15T00:00:00Z');
                """
            )
            await conn.commit()

            # Wrap conn.execute to inject CancelledError right after the first DELETE
            real_execute = conn.execute
            delete_seen = False

            def _cancelling_execute(sql: str, *args, **kwargs):
                nonlocal delete_seen
                if sql.strip().upper().startswith("DELETE FROM MAP_PINS") and not delete_seen:
                    delete_seen = True

                    async def _delete_then_cancel():
                        await real_execute(sql, *args, **kwargs)
                        raise asyncio.CancelledError("Simulated mid-restore cancellation")

                    return _delete_then_cancel()
                return real_execute(sql, *args, **kwargs)

            conn.execute = _cancelling_execute  # type: ignore[method-assign]
            try:
                with pytest.raises(asyncio.CancelledError):
                    await backup_service.import_user_backup(
                        conn,
                        schema_version=1,
                        tables={t: [] for t in backup_service.USER_BACKUP_TABLES},
                    )
            finally:
                conn.execute = real_execute  # type: ignore[method-assign]

            # A subsequent write + commit on the same connection must NOT persist the cancelled DELETE
            await conn.execute(
                "INSERT OR REPLACE INTO app_meta (key, value) VALUES ('after_cancel', '1');"
            )
            await conn.commit()

            async with conn.execute(
                "SELECT COUNT(*) FROM map_pins WHERE title = 'Original Pin';"
            ) as cursor:
                row = await cursor.fetchone()
            assert row is not None and row[0] == 1
        finally:
            await db.close()

    asyncio.run(_run())


def test_browser_cookie_import_session_only_default_and_cookie_header_parse(
    tmp_path: Path, monkeypatch
) -> None:
    """Session-only default keeps cookies in RAM (never writes to .env) and never echoes secrets."""
    from app.routers import settings_backup as sb_router

    client, env_path = _make_client(tmp_path)
    fake_uid = "112233445"
    fake_tok = "v2_browser_imported_secret_tok"
    fake_mid = "mid_browser_imported_777"

    monkeypatch.setattr(
        sb_router,
        "_read_hoyolab_browser_cookies",
        lambda browser: {
            "ltuid_v2": fake_uid,
            "ltoken_v2": fake_tok,
            "ltmid_v2": fake_mid,
        },
    )

    with client:
        # Default persist_cookies=False -> RAM session only!
        res = client.post(
            "/api/settings/import-browser-cookies",
            json={"browser": "edge"},
        )
        assert res.status_code == 200
        body = res.json()
        assert body["has_hoyolab_cookies"] is True
        assert body["cookie_storage"] == "session"
        assert fake_uid not in res.text
        assert fake_tok not in res.text
        assert fake_mid not in res.text

        # .env MUST NOT contain the session-only cookies
        env_contents = env_path.read_text(encoding="utf-8")
        assert fake_tok not in env_contents
        assert fake_uid not in env_contents

        # Single-box cookie_header paste (session-only)
        pasted_tok = "v2_pasted_header_secret_xyz"
        res2 = client.put(
            "/api/settings",
            json={
                "cookie_header": f"foo=bar; ltuid_v2={fake_uid}; ltoken_v2={pasted_tok}; ltmid_v2={fake_mid}",
                "persist_cookies": False,
            },
        )
        assert res2.status_code == 200
        assert res2.json()["cookie_storage"] == "session"
        assert pasted_tok not in res2.text
        assert pasted_tok not in env_path.read_text(encoding="utf-8")

        # Disconnect clears session
        res3 = client.put("/api/settings", json={"clear_hoyolab_cookies": True})
        assert res3.status_code == 200
        assert res3.json()["has_hoyolab_cookies"] is False
        assert res3.json()["cookie_storage"] == "none"


def test_credential_updates_propagate_to_live_hoyolab_service_and_dedupe_env(
    tmp_path: Path, monkeypatch
) -> None:
    """P1 regressions: live hoyolab_service sees session import/Disconnect & duplicate .env keys are all removed."""
    from app.routers import settings_backup as sb_router

    client, env_path = _make_client(tmp_path)
    # Write duplicate cookie entries into .env to test deduplication on Disconnect
    env_path.write_text(
        "# Keep comment\n"
        "UNRELATED_KEY=stay\n"
        "HOYOLAB_LTUID_V2=111111\n"
        "HOYOLAB_LTOKEN_V2=first_dup_token\n"
        "HOYOLAB_LTUID_V2=222222\n"
        "HOYOLAB_LTOKEN_V2=second_dup_token\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(
        sb_router,
        "_read_hoyolab_browser_cookies",
        lambda browser: {
            "ltuid_v2": "555666",
            "ltoken_v2": "v2_live_session_token_abc",
        },
    )

    with client:
        # 1. Session import propagates immediately to app.state.hoyolab_service
        imp = client.post(
            "/api/settings/import-browser-cookies",
            json={"browser": "edge", "persist_cookies": False},
        )
        assert imp.status_code == 200
        svc = client.app.state.hoyolab_service
        assert svc.settings.has_valid_cookie_pair() is True
        assert svc.settings.get_hoyolab_cookies()["ltoken_v2"] == "v2_live_session_token_abc"

        # 2. Disconnect drops credentials from BOTH live hoyolab_service AND every duplicate line in .env
        disc = client.put("/api/settings", json={"clear_hoyolab_cookies": True})
        assert disc.status_code == 200
        assert disc.json()["has_hoyolab_cookies"] is False
        assert svc.settings.has_valid_cookie_pair() is False

        env_after = env_path.read_text(encoding="utf-8")
        assert "UNRELATED_KEY=stay" in env_after
        assert "# Keep comment" in env_after
        assert "HOYOLAB_LTUID_V2" not in env_after
        assert "HOYOLAB_LTOKEN_V2" not in env_after
        assert "first_dup_token" not in env_after
        assert "second_dup_token" not in env_after


def test_delayed_browser_import_cannot_undo_disconnect(
    tmp_path: Path, monkeypatch
) -> None:
    """P1 regression: an in-flight browser import finishing after Disconnect must not restore credentials."""
    import threading
    from app.routers import settings_backup as sb_router

    client, env_path = _make_client(tmp_path)
    started = threading.Event()
    release = threading.Event()

    def _delayed_reader(browser: str) -> dict[str, str]:
        started.set()
        release.wait(timeout=5.0)
        return {
            "ltuid_v2": "777888",
            "ltoken_v2": "v2_stale_in_flight_token",
        }

    monkeypatch.setattr(sb_router, "_read_hoyolab_browser_cookies", _delayed_reader)

    with client:
        result_holder: dict[str, int] = {}

        def _run_import() -> None:
            r = client.post(
                "/api/settings/import-browser-cookies",
                json={"browser": "edge", "persist_cookies": True},
            )
            result_holder["status"] = r.status_code

        t = threading.Thread(target=_run_import)
        t.start()
        assert started.wait(timeout=3.0)

        # Disconnect while browser import is still running
        disc = client.put("/api/settings", json={"clear_hoyolab_cookies": True})
        assert disc.status_code == 200
        assert disc.json()["has_hoyolab_cookies"] is False

        # Release delayed import and verify it does NOT restore RAM or .env credentials
        release.set()
        t.join(timeout=5.0)
        assert result_holder.get("status") == 200

        state_res = client.get("/api/settings")
        assert state_res.json()["has_hoyolab_cookies"] is False
        assert state_res.json()["cookie_storage"] == "none"
        assert client.app.state.hoyolab_service.settings.has_valid_cookie_pair() is False
        assert "v2_stale_in_flight_token" not in env_path.read_text(encoding="utf-8")


def test_inflight_hoyolab_fetch_discarded_and_never_leaks_secret_on_disconnect(
    tmp_path: Path, caplog
) -> None:
    """P1 regression: in-flight notes/roster fetches across Disconnect must not cache results or log old secrets."""
    from types import SimpleNamespace
    from app.services.hoyolab import HoyolabConfigError, HoyolabService

    old_secret = "v2_super_secret_old_session_token_xyz"
    initial_settings = Settings(
        MOCK_MODE=False,
        DATABASE_PATH=str(tmp_path / "inflight.db"),
        HOYOLAB_LTUID_V2=SecretStr("123456"),
        HOYOLAB_LTOKEN_V2=SecretStr(old_secret),
        GENSHIN_UID=800000001,
    )
    cleared_settings = initial_settings.model_copy(
        update={
            "HOYOLAB_LTUID_V2": None,
            "HOYOLAB_LTOKEN_V2": None,
        }
    )

    async def _run_cases() -> None:
        # Case A: delayed success across Disconnect must be discarded and not cached
        started_ok = asyncio.Event()
        release_ok = asyncio.Event()

        class _FakeClientOk:
            async def get_genshin_notes(self, uid: int, autoauth: bool = False):
                started_ok.set()
                await release_ok.wait()
                return SimpleNamespace(
                    current_resin=155,
                    max_resin=200,
                    remaining_resin_recovery_time=3600,
                    completed_commissions=4,
                    max_commissions=4,
                    claimed_commission_reward=True,
                    current_realm_currency=1000,
                    max_realm_currency=2400,
                    remaining_transformer_recovery_time=None,
                    expeditions=[],
                )

        svc_ok = HoyolabService(initial_settings, client_factory=lambda c: _FakeClientOk())
        task_ok = asyncio.create_task(svc_ok.get_notes(refresh=True))
        await started_ok.wait()
        svc_ok.update_settings(cleared_settings, clear_caches=True)
        release_ok.set()

        with pytest.raises(HoyolabConfigError):
            await task_ok
        assert svc_ok._cached_notes is None

        # Case B: delayed failure embedding old_secret across Disconnect must NOT log old_secret
        started_err = asyncio.Event()
        release_err = asyncio.Event()

        class _FakeClientErr:
            async def get_genshin_notes(self, uid: int, autoauth: bool = False):
                started_err.set()
                await release_err.wait()
                raise RuntimeError(f"Upstream rejected token {old_secret}")

        svc_err = HoyolabService(initial_settings, client_factory=lambda c: _FakeClientErr())
        task_err = asyncio.create_task(svc_err.get_notes(refresh=True))
        await started_err.wait()
        svc_err.update_settings(cleared_settings, clear_caches=True)
        release_err.set()

        with pytest.raises(HoyolabConfigError):
            await task_err
        assert svc_err._cached_notes is None

    with caplog.at_level(logging.DEBUG):
        asyncio.run(_run_cases())
    assert old_secret not in caplog.text
