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
        assert result_holder.get("status") == 200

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
                "value": "v2_ff_ok",
                "expires": future_sec,
                "originAttributes": "",
            },
        ],
    )
    monkeypatch.setitem(sys.modules, "rookiepy", fake_mod_with_ff)
    assert sb_router._read_hoyolab_browser_cookies("auto") == {
        "ltuid_v2": "334455",
        "ltoken_v2": "v2_ff_ok",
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
            ("", "ltoken_v2", "v2_healthy_tok", ".hoyolab.com", future_sec, 100),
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
    assert found_bad_ini == {"ltuid_v2": "998877", "ltoken_v2": "v2_healthy_tok"}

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
        assert tok in env_path.read_text(encoding="utf-8")

        # 2. Unrelated preference save (omitting persist_cookies) keeps .env storage intact
        pref_only = client.put("/api/settings", json={"monitor_index": 2})
        assert pref_only.status_code == 200
        assert pref_only.json()["cookie_storage"] == "env"
        assert tok in env_path.read_text(encoding="utf-8")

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
        assert tok in env_path.read_text(encoding="utf-8")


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

    with TestClient(app, base_url="http://127.0.0.1:8000") as client:
        put_res = client.put("/api/settings", json={"monitor_index": 2})
        assert put_res.status_code == 200
        assert put_res.json()["monitor_index"] == 2

        cfg_res = client.get("/api/artifacts/config")
        assert cfg_res.status_code == 200
        assert cfg_res.json()["monitor_index"] == 2

        scan_res = client.post(
            "/api/artifacts/scan",
            headers={"Origin": "http://127.0.0.1:8000"},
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
        assert tok in env_path.read_text(encoding="utf-8")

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
