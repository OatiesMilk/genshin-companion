"""Offline tests for Phase 4: In-App Settings (masked cookies) & 1-Click SQLite Backup/Restore."""

from __future__ import annotations

import asyncio
import logging
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr

from app.config import Settings
from app.db import Database
from app.main import create_app
from app.services import backup as backup_service


def _assert_persisted_cookie(env_path: Path, cookie_key: str, raw_token: str) -> None:
    env_text = env_path.read_text(encoding="utf-8")
    if sys.platform == "win32":
        assert raw_token not in env_text
        assert "dpapi:" in env_text
    else:
        assert raw_token in env_text
    assert Settings(_env_file=env_path).get_hoyolab_cookies()[cookie_key] == raw_token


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
    return (
        TestClient(
            app,
            base_url="http://127.0.0.1:8000",
            headers={"X-Genshin-Companion-Action": "api"},
        ),
        env_path,
    )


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
        _assert_persisted_cookie(env_path, "ltoken_v2", new_token)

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


def test_incomplete_replacement_preserves_saved_session(tmp_path: Path) -> None:
    client, env_path = _make_client(tmp_path)
    saved = {
        "ltuid_v2": "123456789",
        "ltmid_v2": "synthetic-middle-id",
        "ltoken_v2": "synthetic-saved-token",
    }
    with client:
        result = client.put("/api/settings", json={**saved, "persist_cookies": True})
        assert result.status_code == 200
        _assert_persisted_cookie(env_path, "ltoken_v2", saved["ltoken_v2"])
        before = env_path.read_bytes()
        state = client.app.state
        generation = state.settings_generation
        prefix = "ltuid_v2=987654321; ltmid_v2=other-middle-id; ltoken_v2="
        for replacement in [
            {"cookie_header": prefix + "v"},
            {"cookie_header": prefix + "x" * 15, "persist_cookies": False},
            {"cookie_header": "ltuid_v2=987654321; ltmid_v2=other-middle-id"},
            {"cookie_header": "ltuid=123456; ltoken=" + "x" * 15},
            {"cookie_header": prefix + "v; ltuid=123456; ltoken=" + "x" * 16},
            {"ltuid_v2": "987654321", "ltoken_v2": "v"},
            {"ltoken_v2": "x" * 15},
            {"ltuid_v2": "12345"},
            {"ltuid_v2": "123a56"},
            {"ltoken": "x" * 15},
            {"ltuid": "12345"},
            {"ltuid": "123a56"},
        ]:
            response = client.put(
                "/api/settings",
                json={"persist_cookies": True, "monitor_index": 2, **replacement},
            )
            assert response.status_code == 422
            assert "other-middle-id" not in response.text
            assert env_path.read_bytes() == before
            assert state.settings_generation == generation
            assert state.cookie_storage == "env"
            assert state.settings.MONITOR_INDEX == 1
            assert state.settings.get_hoyolab_cookies() == saved
            assert state.hoyolab_service.settings.get_hoyolab_cookies() == saved
        assert Settings(_env_file=env_path).get_hoyolab_cookies() == saved

        legacy = {"ltuid": "123456", "ltoken": "x" * 16}
        result = client.put("/api/settings", json=legacy)
        assert result.status_code == 200
        assert state.settings.get_hoyolab_cookies() == legacy


def test_backup_import_rejects_boolean_schema_version_without_erasing_data(
    tmp_path: Path,
) -> None:
    """P1 regression: schema_version: true must return 422 and leave all 8 tables untouched."""
    client, _ = _make_client(tmp_path)
    expected_tables = list(backup_service.USER_BACKUP_TABLES)

    with client:
        pin_res = client.post(
            "/api/map/pins",
            json={
                "title": "Pre-existing Pin",
                "category": "custom",
                "region": "Mondstadt",
                "x": 12.0,
                "y": 34.0,
            },
        )
        assert pin_res.status_code == 201
        before_pins = client.get("/api/map/pins").json()
        assert len(before_pins) == 1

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
                if (
                    sql.strip().upper().replace('"', "").startswith("DELETE FROM MAP_PINS")
                    and not delete_seen
                ):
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

            # A subsequent write + commit on the same connection must NOT persist
            # the cancelled DELETE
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
                "cookie_header": (
                    f"foo=bar; ltuid_v2={fake_uid}; "
                    f"ltoken_v2={pasted_tok}; ltmid_v2={fake_mid}"
                ),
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
    """P1 regressions: live hoyolab_service sees session import/Disconnect
    and duplicate .env keys are all removed.
    """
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

        # 2. Disconnect drops credentials from BOTH live hoyolab_service
        #    AND every duplicate line in .env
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
    """P1 regression: an in-flight browser import finishing after Disconnect
    must not restore credentials.
    """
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
        assert result_holder.get("status") == 409

        state_res = client.get("/api/settings")
        assert state_res.json()["has_hoyolab_cookies"] is False
        assert state_res.json()["cookie_storage"] == "none"
        assert client.app.state.hoyolab_service.settings.has_valid_cookie_pair() is False
        assert "v2_stale_in_flight_token" not in env_path.read_text(encoding="utf-8")


def test_inflight_hoyolab_fetch_discarded_and_never_leaks_secret_on_disconnect(
    tmp_path: Path, caplog
) -> None:
    """P1 regression: in-flight notes/roster fetches across Disconnect
    must not cache results or log old secrets.
    """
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


def test_firefox_multi_profile_discovery_reads_active_profile_and_wal(
    tmp_path: Path,
) -> None:
    """Multi-profile Firefox discovery picks the active profile and reads WAL-backed cookies."""
    import os
    import sqlite3
    import time
    from types import SimpleNamespace

    from app.routers import settings_backup as sb_router

    ff_root = tmp_path / "Firefox"
    old_prof = ff_root / "Profiles" / "older.default-release"
    active_prof = ff_root / "Profiles" / "active.default-release-1"
    old_prof.mkdir(parents=True)
    active_prof.mkdir(parents=True)

    (ff_root / "profiles.ini").write_text(
        "[Profile0]\n"
        "Name=default-release\n"
        "IsRelative=1\n"
        "Path=Profiles/older.default-release\n"
        "\n"
        "[Profile1]\n"
        "Name=default-release-1\n"
        "IsRelative=1\n"
        "Path=Profiles/active.default-release-1\n",
        encoding="utf-8",
    )

    old_db = old_prof / "cookies.sqlite"
    con_old = sqlite3.connect(str(old_db))
    con_old.execute(
        "CREATE TABLE moz_cookies (id INTEGER PRIMARY KEY, originAttributes TEXT DEFAULT '', "
        "name TEXT, value TEXT, host TEXT, expiry INTEGER, lastAccessed INTEGER)"
    )
    con_old.commit()
    con_old.close()
    os.utime(old_db, (1_700_000_000, 1_700_000_000))

    active_db = active_prof / "cookies.sqlite"
    con_init = sqlite3.connect(str(active_db))
    con_init.execute("PRAGMA journal_mode=WAL;")
    con_init.execute(
        "CREATE TABLE moz_cookies (id INTEGER PRIMARY KEY, originAttributes TEXT DEFAULT '', "
        "name TEXT, value TEXT, host TEXT, expiry INTEGER, lastAccessed INTEGER)"
    )
    con_init.commit()
    con_init.close()

    future_ms = int((time.time() + 86400 * 30) * 1000)
    past_sec = int(time.time() - 3600)

    # Keep a read lock open so the new writes remain in -wal without checkpointing
    con_reader = sqlite3.connect(str(active_db))
    con_writer = sqlite3.connect(str(active_db))
    try:
        con_reader.execute("SELECT COUNT(*) FROM moz_cookies").fetchone()
        con_writer.executemany(
            "INSERT INTO moz_cookies (originAttributes, name, value, host, expiry, lastAccessed) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            [
                ("", "ltuid_v2", "expired_uid_should_ignore", ".hoyolab.com", past_sec, 100),
                ("", "ltuid_v2", "555000111", ".hoyolab.com", future_ms, 200),
                ("", "ltoken_v2", "v2_wal_active_token", ".hoyolab.com", future_ms, 200),
                ("", "ltmid_v2", "mid_wal_active", ".hoyolab.com", future_ms, 200),
            ],
        )
        con_writer.commit()

        discovered = sb_router._discover_firefox_cookie_dbs([ff_root])
        assert discovered == [active_db.resolve(), old_db.resolve()]

        # Case 1: SQLite WAL copy reads the active profile directly even if firefox_based is empty
        fake_rookiepy_empty_fb = SimpleNamespace(
            firefox_based=lambda db_path, domains=None: [],
            firefox=lambda domains=None: [],
        )
        found_wal, err_wal, read_any_wal = sb_router._read_firefox_hoyolab_cookies(
            fake_rookiepy_empty_fb,
            firefox_roots=[ff_root],
        )
        assert err_wal is None
        assert read_any_wal is True
        assert found_wal == {
            "ltuid_v2": "555000111",
            "ltoken_v2": "v2_wal_active_token",
            "ltmid_v2": "mid_wal_active",
        }

        # Case 2: If SQLite copy yields no valid pair (e.g. older DB lacks cookies),
        # rookiepy.firefox_based is tried in active-first order with container verification
        empty_profile = ff_root / "Profiles" / "newer_empty.default"
        empty_profile.mkdir()
        empty_db = empty_profile / "cookies.sqlite"
        con_empty = sqlite3.connect(str(empty_db))
        con_empty.execute(
            "CREATE TABLE moz_cookies (id INTEGER PRIMARY KEY, originAttributes TEXT DEFAULT '', "
            "name TEXT, value TEXT, host TEXT, expiry INTEGER, lastAccessed INTEGER)"
        )
        con_empty.commit()
        con_empty.close()
        future_mtime = time.time() + 60
        os.utime(empty_db, (future_mtime, future_mtime))

        seen_paths: list[str] = []

        def _fake_firefox_based(db_path: str, domains=None):
            seen_paths.append(db_path)
            if Path(db_path).resolve() == empty_db.resolve():
                return [
                    {
                        "name": "ltuid_v2",
                        "value": "555000111",
                        "expires": future_ms,
                        "originAttributes": "",
                    },
                    {
                        "name": "ltoken_v2",
                        "value": "v2_fb_active_token",
                        "expires": future_ms,
                        "originAttributes": "",
                    },
                ]
            return []

        fake_rookiepy_ok = SimpleNamespace(
            firefox_based=_fake_firefox_based,
            firefox=lambda domains=None: [],
        )
        found_fb, err_fb, read_any_fb = sb_router._read_firefox_hoyolab_cookies(
            fake_rookiepy_ok,
            firefox_roots=[ff_root],
        )
        assert err_fb is None
        assert read_any_fb is True
        assert found_fb == {"ltuid_v2": "555000111", "ltoken_v2": "v2_fb_active_token"}
        assert Path(seen_paths[0]).resolve() == empty_db.resolve()
    finally:
        con_writer.close()
        con_reader.close()


def test_browser_auto_import_succeeds_with_firefox_despite_appbound_and_reports_clear_errors(
    tmp_path: Path, monkeypatch
) -> None:
    """Auto-detect prefers Firefox over App-Bound Edge/Chrome and reports clear errors."""
    import sqlite3
    import sys
    import time
    from types import SimpleNamespace

    from app.routers import settings_backup as sb_router

    db_path = tmp_path / "cookies.sqlite"
    con = sqlite3.connect(str(db_path))
    con.execute(
        "CREATE TABLE moz_cookies (id INTEGER PRIMARY KEY, originAttributes TEXT DEFAULT '', "
        "name TEXT, value TEXT, host TEXT, expiry INTEGER, lastAccessed INTEGER)"
    )
    con.commit()
    con.close()

    future_sec = int(time.time() + 86400)

    def _appbound_err(*args, **kwargs):
        raise RuntimeError(
            "Chrome cookies from version v130 can be decrypted only when running as admin "
            "due to appbound encryption!"
        )

    def _missing_brave(*args, **kwargs):
        raise RuntimeError("can't find cookies file")

    monkeypatch.setattr(
        sb_router, "_discover_firefox_cookie_dbs", lambda _roots=None: [db_path]
    )

    # 1. Auto succeeds via Firefox even when Edge/Chrome fail with App-Bound Encryption
    fake_mod_with_ff = SimpleNamespace(
        edge=_appbound_err,
        chrome=_appbound_err,
        brave=_missing_brave,
        firefox=lambda domains=None: [],
        firefox_based=lambda p, domains=None: [
            {
                "name": "ltuid_v2",
                "value": "334455",
                "expires": future_sec,
                "originAttributes": "",
            },
            {
                "name": "ltoken_v2",
                "value": "v2_ff_ok_synthetic",
                "expires": future_sec,
                "originAttributes": "",
            },
        ],
    )
    monkeypatch.setitem(sys.modules, "rookiepy", fake_mod_with_ff)
    assert sb_router._read_hoyolab_browser_cookies("auto") == {
        "ltuid_v2": "334455",
        "ltoken_v2": "v2_ff_ok_synthetic",
    }

    # 2. Selecting Chrome explicitly explains App-Bound Encryption + Manual cookie paste
    with pytest.raises(ValueError) as exc_chrome:
        sb_router._read_hoyolab_browser_cookies("chrome")
    assert "App-Bound Encryption" in str(exc_chrome.value)
    assert "Manual cookie paste" in str(exc_chrome.value)

    # 3. Auto with readable Firefox (0 HoYoLAB cookies) + App-Bound Edge/Chrome
    # reports no active cookies rather than a locked-browser error
    fake_mod_empty_ff = SimpleNamespace(
        edge=_appbound_err,
        chrome=_appbound_err,
        brave=_missing_brave,
        firefox=lambda domains=None: [],
        firefox_based=lambda p, domains=None: [],
    )
    monkeypatch.setitem(sys.modules, "rookiepy", fake_mod_empty_ff)
    with pytest.raises(ValueError) as exc_auto_empty:
        sb_router._read_hoyolab_browser_cookies("auto")
    assert "No active HoYoLAB login cookies found" in str(exc_auto_empty.value)
    assert "locked" not in str(exc_auto_empty.value).lower()


def test_firefox_container_isolation_rejects_split_and_unverified_credentials(
    tmp_path: Path,
) -> None:
    """Round 2 P1 regression: reject split-container/unverified cookies & handle reduced schema."""
    import sqlite3
    import time
    from types import SimpleNamespace

    from app.routers import settings_backup as sb_router

    future_sec = int(time.time() + 86400)

    # 1. Reduced SQLite schema (has originAttributes, lacks lastAccessed):
    #    - Split credentials across containers must be rejected
    ff_root = tmp_path / "Firefox"
    prof_split = ff_root / "Profiles" / "split.default"
    prof_split.mkdir(parents=True)
    split_db = prof_split / "cookies.sqlite"
    con_split = sqlite3.connect(str(split_db))
    con_split.execute(
        "CREATE TABLE moz_cookies (id INTEGER PRIMARY KEY, originAttributes TEXT DEFAULT '', "
        "name TEXT, value TEXT, host TEXT, expiry INTEGER)"
    )
    con_split.executemany(
        "INSERT INTO moz_cookies (originAttributes, name, value, host, expiry) "
        "VALUES (?, ?, ?, ?, ?)",
        [
            ("", "ltuid_v2", "111222", ".hoyolab.com", future_sec),
            ("^userContextId=1", "ltoken_v2", "v2_other_container", ".hoyolab.com", future_sec),
        ],
    )
    con_split.commit()
    con_split.close()

    # Also test split-container & unverified cookies on firefox_based loader
    fake_split_fb = SimpleNamespace(
        firefox_based=lambda p, domains=None: [
            {
                "name": "ltuid_v2",
                "value": "111222",
                "expires": future_sec,
                "originAttributes": "",
            },
            {
                "name": "ltoken_v2",
                "value": "v2_other_container",
                "expires": future_sec,
                "originAttributes": "^userContextId=1",
            },
        ],
        firefox=lambda domains=None: [],
    )
    found_split, _, read_split = sb_router._read_firefox_hoyolab_cookies(
        fake_split_fb, firefox_roots=[ff_root]
    )
    assert read_split is True
    assert found_split == {}

    fake_unverified_fb = SimpleNamespace(
        firefox_based=lambda p, domains=None: [
            {"name": "ltuid_v2", "value": "111222", "expires": future_sec},
            {"name": "ltoken_v2", "value": "v2_no_container_key", "expires": future_sec},
        ],
        firefox=lambda domains=None: [],
    )
    found_unv, _, _ = sb_router._read_firefox_hoyolab_cookies(
        fake_unverified_fb, firefox_roots=[ff_root]
    )
    assert found_unv == {}

    # 2. When no DBs are discovered, rookiepy.firefox fallback enforces same rules
    empty_root = tmp_path / "NoFirefox"
    empty_root.mkdir()
    fake_ff_split = SimpleNamespace(
        firefox=lambda domains=None: [
            {
                "name": "ltuid_v2",
                "value": "111222",
                "expires": future_sec,
                "originAttributes": "",
            },
            {
                "name": "ltoken_v2",
                "value": "v2_other_container",
                "expires": future_sec,
                "originAttributes": "^userContextId=1",
            },
        ]
    )
    assert sb_router._read_firefox_hoyolab_cookies(
        fake_ff_split, firefox_roots=[empty_root]
    )[0] == {}

    fake_ff_unverified = SimpleNamespace(
        firefox=lambda domains=None: [
            {"name": "ltuid_v2", "value": "111222", "expires": future_sec},
            {"name": "ltoken_v2", "value": "v2_unverified", "expires": future_sec},
        ]
    )
    assert sb_router._read_firefox_hoyolab_cookies(
        fake_ff_unverified, firefox_roots=[empty_root]
    )[0] == {}

    # 3. SQLite schema lacking originAttributes column must be rejected (never drop identity)
    no_oa_db = tmp_path / "no_oa.sqlite"
    con_no_oa = sqlite3.connect(str(no_oa_db))
    con_no_oa.execute(
        "CREATE TABLE moz_cookies (id INTEGER PRIMARY KEY, name TEXT, "
        "value TEXT, host TEXT, expiry INTEGER)"
    )
    con_no_oa.executemany(
        "INSERT INTO moz_cookies (name, value, host, expiry) VALUES (?, ?, ?, ?)",
        [
            ("ltuid_v2", "111222", ".hoyolab.com", future_sec),
            ("ltoken_v2", "v2_no_oa", ".hoyolab.com", future_sec),
        ],
    )
    con_no_oa.commit()
    con_no_oa.close()
    assert sb_router._read_firefox_sqlite_copy(no_oa_db) == []

    # 4. Reduced schema (originAttributes present, lastAccessed absent) with valid same-container
    #    credentials in ^userContextId=2 succeeds without mixing ltmid_v2 from default container ""
    valid_reduced_db = tmp_path / "valid_reduced.sqlite"
    con_valid = sqlite3.connect(str(valid_reduced_db))
    con_valid.execute(
        "CREATE TABLE moz_cookies (id INTEGER PRIMARY KEY, originAttributes TEXT DEFAULT '', "
        "name TEXT, value TEXT, host TEXT, expiry INTEGER)"
    )
    con_valid.executemany(
        "INSERT INTO moz_cookies (originAttributes, name, value, host, expiry) "
        "VALUES (?, ?, ?, ?, ?)",
        [
            ("", "ltmid_v2", "mid_default_container", ".hoyolab.com", future_sec),
            ("^userContextId=2", "ltuid_v2", "777888", ".hoyolab.com", future_sec),
            ("^userContextId=2", "ltoken_v2", "v2_container_2_tok", ".hoyolab.com", future_sec),
        ],
    )
    con_valid.commit()
    con_valid.close()
    extracted = sb_router._extract_firefox_container_cookies(
        sb_router._read_firefox_sqlite_copy(valid_reduced_db)
    )
    assert extracted == {"ltuid_v2": "777888", "ltoken_v2": "v2_container_2_tok"}

    # 5. SQL NULL in originAttributes is unknown provenance (must NOT coerce to default "")
    def _make_oa_db(
        filename: str, rows_data: list[tuple[str | None, str, str, int, int]]
    ) -> Path:
        db_p = tmp_path / filename
        con_p = sqlite3.connect(str(db_p))
        con_p.execute(
            "CREATE TABLE moz_cookies (id INTEGER PRIMARY KEY, originAttributes TEXT, "
            "name TEXT, value TEXT, host TEXT, expiry INTEGER, lastAccessed INTEGER)"
        )
        con_p.executemany(
            "INSERT INTO moz_cookies (originAttributes, name, value, host, expiry, lastAccessed) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            rows_data,
        )
        con_p.commit()
        con_p.close()
        return db_p

    # (NULL, '') must be rejected
    null_and_default_db = _make_oa_db(
        "null_and_default.sqlite",
        [
            (None, "ltuid_v2", "111222", ".hoyolab.com", future_sec, 100),
            ("", "ltoken_v2", "v2_default_tok", ".hoyolab.com", future_sec, 100),
        ],
    )
    assert sb_router._read_firefox_sqlite_copy(null_and_default_db) == []

    # (NULL, NULL) must be rejected
    both_null_db = _make_oa_db(
        "both_null.sqlite",
        [
            (None, "ltuid_v2", "111222", ".hoyolab.com", future_sec, 100),
            (None, "ltoken_v2", "v2_null_tok", ".hoyolab.com", future_sec, 100),
        ],
    )
    assert sb_router._read_firefox_sqlite_copy(both_null_db) == []

    # Valid default container ('', '') succeeds while ignoring unrelated NULL ltmid_v2 row
    valid_default_with_null_db = _make_oa_db(
        "valid_default_with_null.sqlite",
        [
            (None, "ltmid_v2", "mid_unknown_null", ".hoyolab.com", future_sec, 100),
            ("", "ltuid_v2", "888999", ".hoyolab.com", future_sec, 100),
            ("", "ltoken_v2", "v2_default_only_tok", ".hoyolab.com", future_sec, 100),
        ],
    )
    extracted_default = sb_router._extract_firefox_container_cookies(
        sb_router._read_firefox_sqlite_copy(valid_default_with_null_db)
    )
    assert extracted_default == {
        "ltuid_v2": "888999",
        "ltoken_v2": "v2_default_only_tok",
    }


def test_firefox_discovery_resilience_to_missing_wal_and_non_utf8_ini(
    tmp_path: Path, monkeypatch
) -> None:
    """Round 2 P1 regression: bad INI encoding or disappearing WAL/DB files do not abort import."""
    import os
    import sqlite3
    import sys
    import time
    from types import SimpleNamespace

    from app.routers import settings_backup as sb_router

    future_sec = int(time.time() + 86400)

    # 1. Non-UTF-8 profiles.ini still discovers healthy profile via filesystem glob
    ff_root = tmp_path / "FirefoxBadIni"
    healthy_prof = ff_root / "Profiles" / "healthy.default"
    healthy_prof.mkdir(parents=True)
    (ff_root / "profiles.ini").write_bytes(b"\xff\xfe[Profile0]\nPath=Profiles/healthy.default\n")

    healthy_db = healthy_prof / "cookies.sqlite"
    con_h = sqlite3.connect(str(healthy_db))
    con_h.execute(
        "CREATE TABLE moz_cookies (id INTEGER PRIMARY KEY, originAttributes TEXT DEFAULT '', "
        "name TEXT, value TEXT, host TEXT, expiry INTEGER, lastAccessed INTEGER)"
    )
    con_h.executemany(
        "INSERT INTO moz_cookies (originAttributes, name, value, host, expiry, lastAccessed) "
        "VALUES (?, ?, ?, ?, ?, ?)",
        [
            ("", "ltuid_v2", "998877", ".hoyolab.com", future_sec, 100),
            ("", "ltoken_v2", "v2_healthy_token", ".hoyolab.com", future_sec, 100),
        ],
    )
    con_h.commit()
    con_h.close()

    discovered = sb_router._discover_firefox_cookie_dbs([ff_root])
    assert discovered == [healthy_db.resolve()]
    found_bad_ini, err_bad_ini, read_bad_ini = sb_router._read_firefox_hoyolab_cookies(
        SimpleNamespace(), firefox_roots=[ff_root]
    )
    assert err_bad_ini is None
    assert read_bad_ini is True
    assert found_bad_ini == {"ltuid_v2": "998877", "ltoken_v2": "v2_healthy_token"}

    # 2. Simulated WAL disappearing race + vanished DB candidate must not abort discovery
    vanished_prof = ff_root / "Profiles" / "vanished.default"
    vanished_prof.mkdir(parents=True)
    vanished_db = vanished_prof / "cookies.sqlite"
    vanished_db.write_bytes(b"")
    healthy_wal = healthy_db.with_name("cookies.sqlite-wal")
    healthy_wal.write_bytes(b"")

    orig_stat = Path.stat
    wal_target = os.path.normcase(str(healthy_wal.resolve()))
    vanished_target = os.path.normcase(str(vanished_db.resolve()))

    def _racy_stat(self: Path, *args, **kwargs):
        resolved_self = os.path.normcase(str(self))
        if resolved_self == wal_target:
            raise FileNotFoundError("WAL disappeared between is_file() and stat()")
        if resolved_self == vanished_target:
            raise FileNotFoundError("DB disappeared before stat()")
        return orig_stat(self, *args, **kwargs)

    monkeypatch.setattr(Path, "stat", _racy_stat)
    racy_dbs = sb_router._discover_firefox_cookie_dbs([ff_root])
    assert racy_dbs == [healthy_db.resolve()]
    monkeypatch.undo()

    # 3. Non-UTF-8 profiles.ini + empty Firefox profile in auto mode falls back cleanly to Edge
    ff_empty_root = tmp_path / "FirefoxEmptyBadIni"
    empty_prof = ff_empty_root / "Profiles" / "empty.default"
    empty_prof.mkdir(parents=True)
    (ff_empty_root / "profiles.ini").write_bytes(b"\xff\xfe[Profile0]\n")
    empty_db = empty_prof / "cookies.sqlite"
    con_e = sqlite3.connect(str(empty_db))
    con_e.execute(
        "CREATE TABLE moz_cookies (id INTEGER PRIMARY KEY, originAttributes TEXT DEFAULT '', "
        "name TEXT, value TEXT, host TEXT, expiry INTEGER, lastAccessed INTEGER)"
    )
    con_e.commit()
    con_e.close()

    monkeypatch.setattr(
        sb_router,
        "_get_default_firefox_roots",
        lambda: [ff_empty_root.resolve()],
    )
    fake_mod_edge = SimpleNamespace(
        edge=lambda domains=None: [
            {"name": "ltuid_v2", "value": "445566", "expires": future_sec},
            {"name": "ltoken_v2", "value": "v2_edge_fallback", "expires": future_sec},
        ],
        chrome=lambda domains=None: [],
        brave=lambda domains=None: [],
        firefox=lambda domains=None: [],
        firefox_based=lambda p, domains=None: [],
    )
    monkeypatch.setitem(sys.modules, "rookiepy", fake_mod_edge)
    assert sb_router._read_hoyolab_browser_cookies("auto") == {
        "ltuid_v2": "445566",
        "ltoken_v2": "v2_edge_fallback",
    }


def test_remember_opt_out_after_import_removes_disk_credentials_and_keeps_ram_session(
    tmp_path: Path, monkeypatch
) -> None:
    """P1 #1 regression: opting out of Remember on this PC after import removes
    persisted disk tokens while keeping the imported session active in RAM, and
    unrelated preference saves leave credential storage untouched.
    """
    from app.routers import settings_backup as sb_router

    client, env_path = _make_client(tmp_path)
    tok = "v2_imported_welcome_token_999"
    monkeypatch.setattr(
        sb_router,
        "_read_hoyolab_browser_cookies",
        lambda browser: {
            "ltuid_v2": "777888999",
            "ltoken_v2": tok,
        },
    )

    with client:
        # 1. User imports with Remember on this PC enabled -> saved to .env
        imp = client.post(
            "/api/settings/import-browser-cookies",
            json={"browser": "firefox", "persist_cookies": True},
        )
        assert imp.status_code == 200
        assert imp.json()["cookie_storage"] == "env"
        _assert_persisted_cookie(env_path, "ltoken_v2", tok)

        # 2. Unrelated preference save (omitting persist_cookies) keeps .env storage intact
        pref_only = client.put("/api/settings", json={"monitor_index": 2})
        assert pref_only.status_code == 200
        assert pref_only.json()["cookie_storage"] == "env"
        _assert_persisted_cookie(env_path, "ltoken_v2", tok)

        # 3. User goes Back, turns Remember off, and finishes Step 2 -> session RAM-only
        opt_out = client.put(
            "/api/settings",
            json={"monitor_index": 3, "persist_cookies": False},
        )
        assert opt_out.status_code == 200
        body = opt_out.json()
        assert body["has_hoyolab_cookies"] is True
        assert body["cookie_storage"] == "session"
        assert body["monitor_index"] == 3

        env_after_opt_out = env_path.read_text(encoding="utf-8")
        assert tok not in env_after_opt_out
        assert "HOYOLAB_LTUID_V2" not in env_after_opt_out
        assert "HOYOLAB_LTOKEN_V2" not in env_after_opt_out

        # Live HoYoLAB service still holds the imported token in RAM
        svc = client.app.state.hoyolab_service
        assert svc.settings.has_valid_cookie_pair() is True
        assert svc.settings.get_hoyolab_cookies()["ltoken_v2"] == tok

        # 4. Unrelated save while in session mode does not resurrect .env tokens
        pref_session = client.put("/api/settings", json={"artifact_hotkey": "F8"})
        assert pref_session.status_code == 200
        assert pref_session.json()["cookie_storage"] == "session"
        assert tok not in env_path.read_text(encoding="utf-8")

        # 5. Re-enabling Remember without re-pasting restores .env persistence
        opt_in = client.put("/api/settings", json={"persist_cookies": True})
        assert opt_in.status_code == 200
        assert opt_in.json()["cookie_storage"] == "env"
        _assert_persisted_cookie(env_path, "ltoken_v2", tok)


def test_monitor_index_update_propagates_to_live_artifact_scan(
    tmp_path: Path, monkeypatch
) -> None:
    """P1 #3 regression: updating MONITOR_INDEX via PUT /api/settings must
    propagate to the running ArtifactService so subsequent scans capture the new monitor.
    """
    import numpy as np

    from app.services import ocr_scorer as ocr_mod
    from app.services.ocr_scorer import ParsedArtifactData

    env_path = tmp_path / ".env"
    env_path.write_text("MOCK_MODE=false\nMONITOR_INDEX=1\n", encoding="utf-8")
    settings = Settings(
        _env_file=None,
        MOCK_MODE=False,
        DATABASE_PATH=str(tmp_path / "monitor_prop.db"),
        ENABLE_HOTKEY=False,
        SERVER_REGION="asia",
        ARTIFACT_HOTKEY="F9",
        MONITOR_INDEX=1,
    )
    app = create_app(settings=settings)
    app.state.env_file_path = env_path

    captured_monitors: list[int] = []

    def _fake_capture(monitor_index: int) -> np.ndarray:
        captured_monitors.append(monitor_index)
        return np.zeros((1080, 1920, 3), dtype=np.uint8)

    def _fake_ocr(_frame: np.ndarray) -> ParsedArtifactData:
        return ParsedArtifactData(
            set_name="Crimson Witch of Flames",
            slot="flower",
            rarity=5,
            level=20,
            main_stat_key="hp",
            main_stat_value=4780.0,
            substats=[
                ("critRate_", 7.0),
                ("critDMG_", 21.0),
                ("atk_", 9.9),
                ("eleMas", 23.0),
            ],
            raw_ocr_text="Flower of Life\nHP 4,780\n+20\nCrimson Witch of Flames",
        )

    monkeypatch.setattr(ocr_mod, "capture_monitor_frame", _fake_capture)
    monkeypatch.setattr(ocr_mod, "run_ocr_on_frame", _fake_ocr)

    with TestClient(
        app,
        base_url="http://127.0.0.1:8000",
        headers={"X-Genshin-Companion-Action": "api"},
    ) as client:
        put_res = client.put("/api/settings", json={"monitor_index": 2})
        assert put_res.status_code == 200
        assert put_res.json()["monitor_index"] == 2

        cfg_res = client.get("/api/artifacts/config")
        assert cfg_res.status_code == 200
        assert cfg_res.json()["monitor_index"] == 2

        scan_res = client.post(
            "/api/artifacts/scan",
            headers={
                "Origin": "http://127.0.0.1:8000",
                "X-Genshin-Companion-Action": "api",
            },
        )
        assert scan_res.status_code == 200
        assert captured_monitors == [2]


def test_repeat_ram_only_import_removes_persisted_env_credentials(
    tmp_path: Path, monkeypatch
) -> None:
    """Round 2 P1 #1 regression: repeating 1-Click Import with persist_cookies=False
    must remove previously persisted .env keys while keeping the RAM session usable,
    even if finishing Step 2 omits persist_cookies.
    """
    from app.routers import settings_backup as sb_router

    client, env_path = _make_client(tmp_path)
    tok = "v2_repeat_import_secret_777"
    monkeypatch.setattr(
        sb_router,
        "_read_hoyolab_browser_cookies",
        lambda browser: {
            "ltuid_v2": "665544332",
            "ltoken_v2": tok,
        },
    )

    with client:
        # 1. Initial import with Remember enabled -> saved on disk
        imp1 = client.post(
            "/api/settings/import-browser-cookies",
            json={"browser": "firefox", "persist_cookies": True},
        )
        assert imp1.status_code == 200
        assert imp1.json()["cookie_storage"] == "env"
        _assert_persisted_cookie(env_path, "ltoken_v2", tok)

        # 2. Repeat import for the same account with Remember turned off (RAM-only)
        imp2 = client.post(
            "/api/settings/import-browser-cookies",
            json={"browser": "firefox", "persist_cookies": False},
        )
        assert imp2.status_code == 200
        assert imp2.json()["has_hoyolab_cookies"] is True
        assert imp2.json()["cookie_storage"] == "session"

        # 3. Finish Step 2 omitting persist_cookies
        finish = client.put("/api/settings", json={"monitor_index": 2})
        assert finish.status_code == 200
        assert finish.json()["has_hoyolab_cookies"] is True
        assert finish.json()["cookie_storage"] == "session"

        # Live service retains RAM session
        svc = client.app.state.hoyolab_service
        assert svc.settings.has_valid_cookie_pair() is True
        assert svc.settings.get_hoyolab_cookies()["ltoken_v2"] == tok

        # Disk .env has zero HoYoLAB tokens and a fresh Settings load has no cookies
        env_disk = env_path.read_text(encoding="utf-8")
        assert tok not in env_disk
        assert "HOYOLAB_LTUID_V2" not in env_disk
        assert "HOYOLAB_LTOKEN_V2" not in env_disk
        fresh_settings = Settings(_env_file=env_path)
        assert fresh_settings.has_valid_cookie_pair() is False


def test_backup_import_enforces_size_row_limits_and_schema_validation(
    tmp_path: Path,
    monkeypatch,
) -> None:
    """P1-5 regression: oversized, over-row, or malformed backups fail before mutating DB."""
    import json

    from app.routers import settings_backup as sb_router

    client, _ = _make_client(tmp_path)
    expected_tables = list(backup_service.USER_BACKUP_TABLES)

    with client:
        # Seed a valid character build + pin first
        build_res = client.post(
            "/api/planner/builds",
            json={
                "character_key": "amber",
                "current_level": 1,
                "current_ascended": False,
                "target_level": 90,
            },
        )
        assert build_res.status_code == 201

        # 1. Oversized payload returns 413
        monkeypatch.setattr(sb_router, "MAX_BACKUP_IMPORT_BYTES", 256)
        big_payload = json.dumps(
            {
                "schema_version": 1,
                "tables": {t: [] for t in expected_tables},
                "pad": "x" * 400,
            }
        )
        r_413 = client.post(
            "/api/backup/import",
            content=big_payload,
            headers={"Content-Type": "application/json"},
        )
        assert r_413.status_code == 413
        monkeypatch.undo()

        # 2. Excessive row count returns 422
        monkeypatch.setattr(backup_service, "MAX_BACKUP_ROWS_PER_TABLE", 2)
        over_rows_payload = {
            "schema_version": 1,
            "tables": {
                **{t: [] for t in expected_tables},
                "exploration_node_states": [
                    {
                        "layer_key": "waypoints",
                        "node_id": f"n{i}",
                        "collected_at": "2026-12-16T00:00:00Z",
                        "map_key": "teyvat",
                    }
                    for i in range(3)
                ],
            },
        }
        assert client.post("/api/backup/import", json=over_rows_payload).status_code == 422
        monkeypatch.undo()

        # 3. Malformed character_builds rows (unknown key, corrupt JSON, bad ISO date) return 422
        base_build_row = {
            "character_key": "amber",
            "character_name": "Amber",
            "element": "Pyro",
            "is_prefarm": 0,
            "current_level": 20,
            "current_ascended": 0,
            "target_level": 50,
            "normal_current": 1,
            "normal_target": 6,
            "skill_current": 1,
            "skill_target": 6,
            "burst_current": 1,
            "burst_target": 6,
            "progress_json": "{}",
            "completed": 0,
            "created_at": "2026-12-16T00:00:00Z",
            "updated_at": "2026-12-16T00:00:00Z",
        }
        for bad_patch in (
            {"character_key": "nonexistent_char"},
            {"progress_json": "{not-json"},
            {"created_at": "bad-date"},
        ):
            bad_backup = {
                "schema_version": 1,
                "tables": {
                    **{t: [] for t in expected_tables},
                    "character_builds": [{**base_build_row, **bad_patch}],
                },
            }
            assert client.post("/api/backup/import", json=bad_backup).status_code == 422

        # Existing build remains intact and GET /api/planner/builds returns 200
        builds_res = client.get("/api/planner/builds")
        assert builds_res.status_code == 200
        assert len(builds_res.json()) == 1

        # 4. Valid multi-table export -> import round-trip succeeds cleanly
        assert (
            client.post(
                "/api/planner/weapons/builds",
                json={"weapon_key": "favonius_sword", "current_level": 20, "target_level": 50},
            ).status_code
            == 201
        )
        assert (
            client.post(
                "/api/planner/goals",
                json={
                    "goal_type": "character",
                    "target_name": "Amber",
                    "material_name": "Teachings of Freedom",
                    "domain_name": "Forsaken Rift",
                    "open_days": ["Monday", "Thursday", "Sunday"],
                },
            ).status_code
            == 201
        )
        assert (
            client.post(
                "/api/timers",
                json={"label": "Test Timer", "category": "custom", "duration_seconds": 60},
            ).status_code
            == 201
        )
        assert (
            client.post(
                "/api/map/pins",
                json={
                    "title": "RoundTrip Pin",
                    "category": "custom",
                    "region": "Mondstadt",
                    "x": 15.0,
                    "y": 25.0,
                },
            ).status_code
            == 201
        )
        exported = client.get("/api/backup/export").json()
        restored = client.post("/api/backup/import", json=exported)
        assert restored.status_code == 200
        assert restored.json()["total_rows"] >= 5
        assert client.get("/api/planner/builds").status_code == 200
        assert client.get("/api/planner/weapons/builds").status_code == 200


def test_credential_replacement_clears_stale_cookie_keys_and_firefox_ro_import(
    tmp_path: Path,
    monkeypatch,
) -> None:
    """P2-1 regression: replacing credentials clears stale cookie keys & Firefox uses RO URI."""
    import sqlite3

    from app import paths as app_paths
    from app.routers import settings_backup as sb_router

    client, env_path = _make_client(
        tmp_path,
        HOYOLAB_LTUID="111",
        HOYOLAB_LTOKEN="old_legacy_tok",
        HOYOLAB_LTMID_V2="old_ltmid_tok",
    )
    with client:
        # 1. Persist new v2 pair without ltmid_v2 -> stale legacy & ltmid keys cleared in RAM + .env
        res = client.put(
            "/api/settings",
            json={
                "ltuid_v2": "222333",
                "ltoken_v2": "v2_fresh_token_only",
                "persist_cookies": True,
            },
        )
        assert res.status_code == 200
        cookies = client.app.state.hoyolab_service.settings.get_hoyolab_cookies()
        assert cookies == {"ltuid_v2": "222333", "ltoken_v2": "v2_fresh_token_only"}

        env_text = env_path.read_text(encoding="utf-8")
        assert "HOYOLAB_LTUID=" not in env_text
        assert "HOYOLAB_LTOKEN=" not in env_text
        assert "HOYOLAB_LTMID_V2=" not in env_text
        _assert_persisted_cookie(env_path, "ltoken_v2", "v2_fresh_token_only")

        # 2. Browser import replaces previous keys cleanly as well
        monkeypatch.setattr(
            sb_router,
            "_read_hoyolab_browser_cookies",
            lambda _b: {"ltuid_v2": "444555", "ltoken_v2": "v2_imported_only"},
        )
        imp = client.post(
            "/api/settings/import-browser-cookies",
            json={"browser": "edge", "persist_cookies": True},
        )
        assert imp.status_code == 200
        assert client.app.state.hoyolab_service.settings.get_hoyolab_cookies() == {
            "ltuid_v2": "444555",
            "ltoken_v2": "v2_imported_only",
        }

    # 3. Firefox reader opens unlocked SQLite via read-only URI without staging copies
    ff_db = tmp_path / "cookies.sqlite"
    con = sqlite3.connect(str(ff_db))
    con.execute(
        "CREATE TABLE moz_cookies (id INTEGER PRIMARY KEY, originAttributes TEXT, "
        "name TEXT, value TEXT, host TEXT, expiry INTEGER, lastAccessed INTEGER);"
    )
    con.execute(
        "INSERT INTO moz_cookies (originAttributes, name, value, host, expiry, lastAccessed) "
        "VALUES ('', 'ltuid_v2', '987654', '.hoyolab.com', 4102444800, 100);"
    )
    con.execute(
        "INSERT INTO moz_cookies (originAttributes, name, value, host, expiry, lastAccessed) "
        "VALUES ('', 'ltoken_v2', 'v2_ff_ro_secret1', '.hoyolab.com', 4102444800, 100);"
    )
    con.commit()
    con.close()

    stage_dir = tmp_path / "app_data" / "tmp_browser_import"
    monkeypatch.setattr(sb_router, "get_browser_import_temp_dir", lambda: stage_dir)
    monkeypatch.setattr(app_paths, "get_browser_import_temp_dir", lambda: stage_dir)
    extracted = sb_router._read_firefox_sqlite_copy(ff_db)
    assert {c["name"]: c["value"] for c in extracted} == {
        "ltuid_v2": "987654",
        "ltoken_v2": "v2_ff_ro_secret1",
    }
    assert not stage_dir.exists()

    # 4. Leftover staging files are cleaned on startup via cleanup_browser_import_temp
    stale_sub = stage_dir / "orphan"
    stale_sub.mkdir(parents=True, exist_ok=True)
    (stale_sub / "cookies.sqlite").write_bytes(b"stale")
    assert app_paths.cleanup_browser_import_temp(stage_dir) >= 1
    assert list(stage_dir.iterdir()) == []


def test_env_case_insensitive_replacement_and_disconnect_survives_reload(
    tmp_path: Path,
) -> None:
    """Round 1 P1 #1: mixed-case .env cookie keys must be cleared on replacement & disconnect."""
    env_path = tmp_path / ".env"
    old_uid = "101010101"
    old_tok = "v2_old_lowercase_secret_111"
    old_mid = "mid_old_lowercase_secret_222"
    env_path.write_text(
        "MOCK_MODE=true\n"
        "UNRELATED_KEEP=yes\n"
        f"hoyolab_ltuid_v2={old_uid}\n"
        f"HoYoLab_LToken_V2={old_tok}\n"
        f"hoyolab_ltmid_v2={old_mid}\n",
        encoding="utf-8",
    )

    initial_settings = Settings(
        _env_file=env_path,
        MOCK_MODE=True,
        DATABASE_PATH=str(tmp_path / "case_env.db"),
        ENABLE_HOTKEY=False,
    )
    assert initial_settings.get_hoyolab_cookies() == {
        "ltuid_v2": old_uid,
        "ltoken_v2": old_tok,
        "ltmid_v2": old_mid,
    }

    app = create_app(settings=initial_settings)
    app.state.env_file_path = env_path
    with TestClient(
        app,
        base_url="http://127.0.0.1:8000",
        headers={"X-Genshin-Companion-Action": "api"},
    ) as client:
        new_uid = "202020202"
        new_tok = "v2_new_pair_secret_333"
        rep_res = client.put(
            "/api/settings",
            json={
                "ltuid_v2": new_uid,
                "ltoken_v2": new_tok,
                "persist_cookies": True,
            },
        )
        assert rep_res.status_code == 200
        reloaded = Settings(_env_file=env_path)
        assert reloaded.get_hoyolab_cookies() == {
            "ltuid_v2": new_uid,
            "ltoken_v2": new_tok,
        }
        disk_after_replace = env_path.read_text(encoding="utf-8")
        assert old_mid not in disk_after_replace
        assert "hoyolab_ltmid_v2" not in disk_after_replace.lower()

        disc_res = client.put("/api/settings", json={"clear_hoyolab_cookies": True})
        assert disc_res.status_code == 200
        assert disc_res.json()["has_hoyolab_cookies"] is False

        reloaded_after_disc = Settings(_env_file=env_path)
        assert reloaded_after_disc.has_valid_cookie_pair() is False
        assert reloaded_after_disc.get_hoyolab_cookies() == {}
        disk_after_disc = env_path.read_text(encoding="utf-8")
        assert "UNRELATED_KEEP=yes" in disk_after_disc
        assert old_tok not in disk_after_disc
        assert new_tok not in disk_after_disc


def test_explicit_persistence_encrypts_complete_cookie_set_across_legacy_and_session(
    tmp_path: Path,
) -> None:
    """Round 1 P1 #2: persist_cookies=True encrypts and persists the full resulting cookie set."""
    # Case A & B: starting from an uppercase plaintext .env v2 triplet
    env_a = tmp_path / "legacy.env"
    uid_a = "303030303"
    tok_a = "v2_plaintext_legacy_tok_aaa"
    mid_a = "mid_plaintext_legacy_bbb"
    env_a.write_text(
        "MOCK_MODE=true\n"
        f"HOYOLAB_LTUID_V2={uid_a}\n"
        f"HOYOLAB_LTOKEN_V2={tok_a}\n"
        f"HOYOLAB_LTMID_V2={mid_a}\n",
        encoding="utf-8",
    )
    settings_a = Settings(
        _env_file=env_a,
        MOCK_MODE=True,
        DATABASE_PATH=str(tmp_path / "legacy_persist.db"),
        ENABLE_HOTKEY=False,
    )
    app_a = create_app(settings=settings_a)
    app_a.state.env_file_path = env_a
    with TestClient(
        app_a,
        base_url="http://127.0.0.1:8000",
        headers={"X-Genshin-Companion-Action": "api"},
    ) as client_a:
        confirm_res = client_a.put("/api/settings", json={"persist_cookies": True})
        assert confirm_res.status_code == 200
        assert confirm_res.json()["cookie_storage"] == "env"
        _assert_persisted_cookie(env_a, "ltuid_v2", uid_a)
        _assert_persisted_cookie(env_a, "ltoken_v2", tok_a)
        _assert_persisted_cookie(env_a, "ltmid_v2", mid_a)
        assert Settings(_env_file=env_a).get_hoyolab_cookies() == {
            "ltuid_v2": uid_a,
            "ltoken_v2": tok_a,
            "ltmid_v2": mid_a,
        }

        rotated_a = "v2_rotated_legacy_tok_ccc"
        rot_res = client_a.put(
            "/api/settings",
            json={"ltoken_v2": rotated_a, "persist_cookies": True},
        )
        assert rot_res.status_code == 200
        _assert_persisted_cookie(env_a, "ltuid_v2", uid_a)
        _assert_persisted_cookie(env_a, "ltoken_v2", rotated_a)
        _assert_persisted_cookie(env_a, "ltmid_v2", mid_a)
        assert Settings(_env_file=env_a).get_hoyolab_cookies() == {
            "ltuid_v2": uid_a,
            "ltoken_v2": rotated_a,
            "ltmid_v2": mid_a,
        }

    # Case C: starting from a session-only RAM triplet, rotating token with persist_cookies=True
    env_b = tmp_path / "session.env"
    env_b.write_text("MOCK_MODE=true\n", encoding="utf-8")
    uid_b = "404040404"
    tok_b1 = "v2_session_initial_ddd"
    tok_b2 = "v2_session_rotated_eee"
    mid_b = "mid_session_fff"
    settings_b = Settings(
        _env_file=env_b,
        MOCK_MODE=True,
        DATABASE_PATH=str(tmp_path / "session_persist.db"),
        ENABLE_HOTKEY=False,
    )
    app_b = create_app(settings=settings_b)
    app_b.state.env_file_path = env_b
    with TestClient(
        app_b,
        base_url="http://127.0.0.1:8000",
        headers={"X-Genshin-Companion-Action": "api"},
    ) as client_b:
        ses_res = client_b.put(
            "/api/settings",
            json={
                "ltuid_v2": uid_b,
                "ltoken_v2": tok_b1,
                "ltmid_v2": mid_b,
                "persist_cookies": False,
            },
        )
        assert ses_res.status_code == 200
        assert ses_res.json()["cookie_storage"] == "session"

        rot_ses_res = client_b.put(
            "/api/settings",
            json={"ltoken_v2": tok_b2, "persist_cookies": True},
        )
        assert rot_ses_res.status_code == 200
        assert rot_ses_res.json()["cookie_storage"] == "env"
        _assert_persisted_cookie(env_b, "ltuid_v2", uid_b)
        _assert_persisted_cookie(env_b, "ltoken_v2", tok_b2)
        _assert_persisted_cookie(env_b, "ltmid_v2", mid_b)
        assert Settings(_env_file=env_b).get_hoyolab_cookies() == {
            "ltuid_v2": uid_b,
            "ltoken_v2": tok_b2,
            "ltmid_v2": mid_b,
        }


def test_backup_import_rejects_padded_timestamps_without_breaking_reads(
    tmp_path: Path,
) -> None:
    """Round 1 P1 #3: whitespace-padded timestamps must fail 422 before mutating SQLite."""
    client, _ = _make_client(tmp_path)
    with client:
        assert (
            client.post(
                "/api/timers",
                json={"label": "Timer A", "category": "custom", "duration_seconds": 120},
            ).status_code
            == 201
        )
        assert (
            client.post(
                "/api/map/pins",
                json={
                    "title": "Pin A",
                    "category": "custom",
                    "region": "Mondstadt",
                    "x": 10.0,
                    "y": 20.0,
                },
            ).status_code
            == 201
        )
        exported = client.get("/api/backup/export").json()

        bad_timer = dict(exported)
        bad_timer_tables = {k: [dict(r) for r in v] for k, v in exported["tables"].items()}
        bad_timer_tables["respawn_timers"][0]["expires_at"] = (
            f" {bad_timer_tables['respawn_timers'][0]['expires_at']} "
        )
        bad_timer["tables"] = bad_timer_tables
        assert client.post("/api/backup/import", json=bad_timer).status_code == 422

        bad_pin = dict(exported)
        bad_pin_tables = {k: [dict(r) for r in v] for k, v in exported["tables"].items()}
        bad_pin_tables["map_pins"][0]["updated_at"] = (
            f" {bad_pin_tables['map_pins'][0]['updated_at']} "
        )
        bad_pin["tables"] = bad_pin_tables
        assert client.post("/api/backup/import", json=bad_pin).status_code == 422

        timers_res = client.get("/api/timers")
        pins_res = client.get("/api/map/pins")
        assert timers_res.status_code == 200
        assert pins_res.status_code == 200
        assert len(timers_res.json()) == 1
        assert len(pins_res.json()) == 1


def test_backup_export_and_import_round_trips_multimillion_mora_goal(
    tmp_path: Path,
) -> None:
    """Round 1 P1 #4: genuine multi-million Mora farming goals must round-trip cleanly."""
    client, _ = _make_client(tmp_path)
    with client:
        goal_res = client.post(
            "/api/planner/goals",
            json={
                "goal_type": "character",
                "target_name": "Furina",
                "material_name": "Mora",
                "domain_name": "Blossom of Wealth",
                "open_days": ["Sunday"],
                "current_count": 1_250_000,
                "target_count": 7_000_000,
            },
        )
        assert goal_res.status_code == 201

        exported = client.get("/api/backup/export").json()
        restored = client.post("/api/backup/import", json=exported)
        assert restored.status_code == 200
        assert restored.json()["restored_counts"]["farming_goals"] == 1

        goals = client.get("/api/planner/goals").json()
        assert len(goals) == 1
        assert goals[0]["target_count"] == 7_000_000
        assert goals[0]["current_count"] == 1_250_000


def test_backup_import_stream_cutoff_stops_before_reading_excess_chunks(
    tmp_path: Path,
    monkeypatch,
) -> None:
    """Round 1 P1 #5: chunked uploads exceeding cap without Content-Length abort early."""
    from app.routers import settings_backup as sb_router

    settings = Settings(
        MOCK_MODE=True,
        DATABASE_PATH=str(tmp_path / "stream_limit.db"),
        ENABLE_HOTKEY=False,
    )
    app = create_app(settings=settings)
    with TestClient(
        app,
        base_url="http://127.0.0.1:8000",
        headers={"X-Genshin-Companion-Action": "api"},
    ) as client:
        assert (
            client.post(
                "/api/map/pins",
                json={
                    "title": "Preserved Pin",
                    "category": "custom",
                    "region": "Mondstadt",
                    "x": 5.0,
                    "y": 5.0,
                },
            ).status_code
            == 201
        )

        monkeypatch.setattr(sb_router, "MAX_BACKUP_IMPORT_BYTES", 64 * 1024)
        chunks = [b"x" * (16 * 1024) for _ in range(13)]
        chunk_idx = 0
        chunks_pulled = 0

        async def _run_asgi_stream() -> tuple[int, int]:
            nonlocal chunk_idx, chunks_pulled
            scope = {
                "type": "http",
                "asgi": {"version": "3.0"},
                "http_version": "1.1",
                "method": "POST",
                "scheme": "http",
                "path": "/api/backup/import",
                "raw_path": b"/api/backup/import",
                "query_string": b"",
                "headers": [
                    (b"host", b"127.0.0.1:8000"),
                    (b"origin", b"http://127.0.0.1:8000"),
                    (b"content-type", b"application/json"),
                    (b"x-genshin-companion-action", b"api"),
                ],
                "client": ("127.0.0.1", 54321),
                "server": ("127.0.0.1", 8000),
                "app": app,
            }

            async def receive():
                nonlocal chunk_idx, chunks_pulled
                if chunk_idx < len(chunks):
                    data = chunks[chunk_idx]
                    chunk_idx += 1
                    chunks_pulled += 1
                    return {
                        "type": "http.request",
                        "body": data,
                        "more_body": chunk_idx < len(chunks),
                    }
                return {"type": "http.request", "body": b"", "more_body": False}

            response_status = 0

            async def send(message):
                nonlocal response_status
                if message["type"] == "http.response.start":
                    response_status = message["status"]

            await app(scope, receive, send)
            return response_status, chunks_pulled

        status_code, pulled = asyncio.run(_run_asgi_stream())
        assert status_code == 413
        assert pulled == 5

        pins_after = client.get("/api/map/pins").json()
        assert len(pins_after) == 1
        assert pins_after[0]["title"] == "Preserved Pin"
