from __future__ import annotations

import logging
from pathlib import Path

import aiosqlite
import pytest

from app.config import Settings
from app.db import Database


def test_settings_secrets_are_masked_and_sanitized() -> None:
    secret_val = "super_secret_ltoken_value_999"
    settings = Settings(
        MOCK_MODE=False,
        HOYOLAB_LTUID="1234567",
        HOYOLAB_LTOKEN=secret_val,
        HOYOLAB_LTUID_V2="",
        HOYOLAB_LTOKEN_V2="   ",
        GENSHIN_UID="",
    )

    assert settings.GENSHIN_UID is None
    assert settings.HOYOLAB_LTUID_V2 is None
    assert settings.HOYOLAB_LTOKEN_V2 is None
    assert secret_val not in repr(settings)
    assert secret_val not in str(settings)
    assert settings.has_valid_cookie_pair() is True

    raw_err = (
        f"Request failed with ltoken={secret_val} and cookie_token=abc123 "
        f"and raw {secret_val}"
    )
    sanitized = settings.sanitize_text(raw_err)
    assert secret_val not in sanitized
    assert "abc123" not in sanitized
    assert "[REDACTED]" in sanitized


def test_cache_ttl_is_clamped_in_live_mode() -> None:
    low = Settings(MOCK_MODE=False, HOYOLAB_CACHE_TTL_SECONDS=10)
    mid = Settings(MOCK_MODE=False, HOYOLAB_CACHE_TTL_SECONDS=420)
    high = Settings(MOCK_MODE=False, HOYOLAB_CACHE_TTL_SECONDS=3600)

    assert low.effective_cache_ttl_seconds == 300
    assert mid.effective_cache_ttl_seconds == 420
    assert high.effective_cache_ttl_seconds == 600


async def test_database_creates_parents_and_enforces_constraints(tmp_path: Path) -> None:
    db_path = tmp_path / "nested" / "dir" / "companion.db"
    db = Database(str(db_path))
    conn = await db.connect()
    try:
        assert db_path.exists()
        async with conn.execute("PRAGMA foreign_keys;") as cursor:
            row = await cursor.fetchone()
            assert row is not None and row[0] == 1

        with pytest.raises(aiosqlite.IntegrityError):
            await conn.execute(
                """
                INSERT INTO farming_goals (
                    goal_type, target_name, material_name, domain_name, open_days,
                    priority, created_at, updated_at
                ) VALUES ('character', 'Fischl', 'Ballad', 'Forsaken Rift', '["Wednesday"]',
                          9, '2026-12-08T00:00:00Z', '2026-12-08T00:00:00Z')
                """
            )

        with pytest.raises(aiosqlite.IntegrityError):
            await conn.execute(
                """
                INSERT INTO respawn_timers (
                    label, category, duration_seconds, started_at, expires_at
                ) VALUES ('Invalid', 'custom', 0, '2026-12-08T00:00:00Z', '2026-12-08T00:00:00Z')
                """
            )
    finally:
        await db.close()


def test_logging_does_not_leak_cookies_from_settings(caplog: pytest.LogCaptureFixture) -> None:
    settings = Settings(MOCK_MODE=False, HOYOLAB_LTUID="88888", HOYOLAB_LTOKEN="secret_tok_xyz")
    with caplog.at_level(logging.INFO):
        logging.getLogger("test").info("Settings repr: %r", settings)
    assert "secret_tok_xyz" not in caplog.text
