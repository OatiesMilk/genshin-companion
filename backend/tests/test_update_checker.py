"""Offline tests for GitHub Releases update checker service and endpoint."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path

from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app
from app.services.updates import (
    UpdateCheckService,
    is_newer_version,
    is_safe_github_url,
    is_valid_github_repo,
    parse_semver,
    pick_release_download,
)


def test_semver_comparison_and_github_url_allowlist() -> None:
    assert is_valid_github_repo("oatie/genshin-companion") is True
    assert is_valid_github_repo("oatie/repo.v2") is True
    assert is_valid_github_repo("") is False
    assert is_valid_github_repo("no-slash") is False
    assert is_valid_github_repo("oatie/../evil") is False
    assert is_valid_github_repo("oatie/a/b") is False

    assert parse_semver("v0.5.0") == (0, 5, 0, False)
    assert parse_semver("0.5.0-beta.1") == (0, 5, 0, True)
    assert parse_semver("not-a-tag") is None

    assert is_newer_version("v0.5.0", "0.4.0") is True
    assert is_newer_version("v0.4.0", "0.4.0") is False
    assert is_newer_version("v0.3.9", "0.4.0") is False
    # Never auto-notify prereleases as stable updates
    assert is_newer_version("v0.5.0-rc.1", "0.4.0") is False

    assert is_safe_github_url("https://github.com/oatie/gc/releases/tag/v0.5.0") is True
    assert (
        is_safe_github_url(
            "https://objects.githubusercontent.com/github-production-release-asset/123"
        )
        is True
    )
    assert (
        is_safe_github_url(
            "https://release-assets.githubusercontent.com/github-production-release-asset/123"
        )
        is True
    )
    assert is_safe_github_url("http://github.com/oatie/gc") is False
    assert is_safe_github_url("https://evil.example.com/setup.exe") is False
    assert is_safe_github_url("https://user:pass@github.com/oatie/gc") is False
    assert is_safe_github_url("https://github.com:8443/oatie/gc") is False
    assert is_safe_github_url("https://github.com\\evil") is False

    assets = [
        {
            "name": "GenshinCompanion-0.5.0-portable.zip",
            "browser_download_url": "https://github.com/oatie/gc/releases/download/v0.5.0/GenshinCompanion-0.5.0-portable.zip",
        },
        {
            "name": "GenshinCompanion-Setup-0.5.0.exe",
            "browser_download_url": "https://github.com/oatie/gc/releases/download/v0.5.0/GenshinCompanion-Setup-0.5.0.exe",
        },
        {
            "name": "evil-setup.exe",
            "browser_download_url": "https://evil.example.com/evil-setup.exe",
        },
    ]
    dl_url, asset_name = pick_release_download(
        assets, "https://github.com/oatie/gc/releases/tag/v0.5.0"
    )
    assert asset_name == "GenshinCompanion-Setup-0.5.0.exe"
    assert (
        dl_url
        == "https://github.com/oatie/gc/releases/download/v0.5.0/GenshinCompanion-Setup-0.5.0.exe"
    )


def test_update_check_unconfigured_and_offline_mock_make_no_network_calls(
    tmp_path: Path,
) -> None:
    app_unconf = create_app(
        Settings(
            _env_file=None,
            MOCK_MODE=True,
            GITHUB_REPO="",
            DATABASE_PATH=str(tmp_path / "unconf.db"),
        )
    )
    with TestClient(app_unconf) as client:
        res = client.get("/api/app/update-check")
        assert res.status_code == 200
        body = res.json()
        assert body["status"] == "unconfigured"
        assert body["update_available"] is False
        assert body["repo"] == ""

    app_mock = create_app(
        Settings(
            _env_file=None,
            MOCK_MODE=True,
            GITHUB_REPO="oatie/genshin-companion",
            DATABASE_PATH=str(tmp_path / "mock.db"),
        )
    )
    with TestClient(app_mock) as client:
        res = client.get("/api/app/update-check")
        assert res.status_code == 200
        body = res.json()
        assert body["status"] == "offline_mock"
        assert body["update_available"] is False
        assert body["repo"] == "oatie/genshin-companion"


def test_update_check_detects_release_picks_windows_installer_and_respects_cache_and_cooldown(
    tmp_path: Path,
) -> None:
    now = datetime(2026, 12, 16, 12, 0, 0, tzinfo=UTC)
    calls: list[str] = []

    async def _fake_fetcher(url: str) -> dict:
        calls.append(url)
        return {
            "tag_name": "v0.5.0",
            "html_url": "https://github.com/oatie/genshin-companion/releases/tag/v0.5.0",
            "published_at": "2026-12-16T10:00:00Z",
            "assets": [
                {
                    "name": "GenshinCompanion-0.5.0.zip",
                    "browser_download_url": "https://github.com/oatie/genshin-companion/releases/download/v0.5.0/GenshinCompanion-0.5.0.zip",
                },
                {
                    "name": "GenshinCompanion-Setup-0.5.0.exe",
                    "browser_download_url": "https://github.com/oatie/genshin-companion/releases/download/v0.5.0/GenshinCompanion-Setup-0.5.0.exe",
                },
            ],
        }

    settings = Settings(
        _env_file=None,
        MOCK_MODE=False,
        GITHUB_REPO="oatie/genshin-companion",
        DATABASE_PATH=str(tmp_path / "live_update.db"),
    )
    svc = UpdateCheckService(
        settings,
        current_version="0.4.0",
        fetcher=_fake_fetcher,
        clock=lambda: now,
        cache_ttl_seconds=3600,
        manual_cooldown_seconds=60,
    )
    app = create_app(settings, update_service=svc)

    with TestClient(app) as client:
        r1 = client.get("/api/app/update-check")
        assert r1.status_code == 200
        b1 = r1.json()
        assert b1["status"] == "update_available"
        assert b1["update_available"] is True
        assert b1["current_version"] == "0.4.0"
        assert b1["latest_version"] == "0.5.0"
        assert b1["asset_name"] == "GenshinCompanion-Setup-0.5.0.exe"
        assert len(calls) == 1

        # Cached within TTL -> zero extra fetches
        now = now + timedelta(seconds=20)
        r2 = client.get("/api/app/update-check")
        assert r2.status_code == 200
        assert len(calls) == 1

        # force=true within 60s manual cooldown still uses cache
        r3 = client.get("/api/app/update-check?force=true")
        assert r3.status_code == 200
        assert len(calls) == 1

        # force=true after 60s manual cooldown fetches again
        now = now + timedelta(seconds=65)
        r4 = client.get("/api/app/update-check?force=true")
        assert r4.status_code == 200
        assert len(calls) == 2

        # /api/health remains strictly unchanged
        health = client.get("/api/health").json()
        assert set(health.keys()) == {"status", "mock_mode", "active_modules"}


def test_update_check_handles_upstream_failure_without_500(tmp_path: Path) -> None:
    now = datetime(2026, 12, 16, 12, 0, 0, tzinfo=UTC)
    attempts = 0

    async def _failing_fetcher(url: str) -> dict:
        nonlocal attempts
        attempts += 1
        raise RuntimeError(f"Connection timed out fetching {url}")

    settings = Settings(
        _env_file=None,
        MOCK_MODE=False,
        GITHUB_REPO="oatie/genshin-companion",
        DATABASE_PATH=str(tmp_path / "err_update.db"),
    )
    svc = UpdateCheckService(
        settings,
        current_version="0.4.0",
        fetcher=_failing_fetcher,
        clock=lambda: now,
        manual_cooldown_seconds=60,
    )
    app = create_app(settings, update_service=svc)

    with TestClient(app) as client:
        r1 = client.get("/api/app/update-check")
        assert r1.status_code == 200
        b1 = r1.json()
        assert b1["status"] == "error"
        assert b1["update_available"] is False
        assert attempts == 1

        # Failure cooldown prevents immediate retry hammer
        now = now + timedelta(seconds=15)
        r2 = client.get("/api/app/update-check?force=true")
        assert r2.status_code == 200
        assert r2.json()["status"] == "error"
        assert attempts == 1


def test_update_check_failed_refresh_clears_prior_success_and_recovers_after_cooldown(
    tmp_path: Path,
) -> None:
    now = datetime(2026, 12, 16, 12, 0, 0, tzinfo=UTC)
    should_fail = False
    tag_to_return = "v0.5.0"
    calls = 0

    async def _flaky_fetcher(url: str) -> dict:
        del url
        nonlocal calls
        calls += 1
        if should_fail:
            raise ConnectionError("Simulated GitHub outage")
        return {
            "tag_name": tag_to_return,
            "html_url": f"https://github.com/oatie/gc/releases/tag/{tag_to_return}",
            "published_at": "2026-12-16T10:00:00Z",
            "assets": [
                {
                    "name": f"GenshinCompanion-Setup-{tag_to_return.lstrip('v')}.exe",
                    "browser_download_url": (
                        f"https://github.com/oatie/gc/releases/download/{tag_to_return}/"
                        f"GenshinCompanion-Setup-{tag_to_return.lstrip('v')}.exe"
                    ),
                }
            ],
        }

    settings = Settings(
        _env_file=None,
        MOCK_MODE=False,
        GITHUB_REPO="oatie/gc",
        DATABASE_PATH=str(tmp_path / "flaky_update.db"),
    )
    svc = UpdateCheckService(
        settings,
        current_version="0.4.0",
        fetcher=_flaky_fetcher,
        clock=lambda: now,
        cache_ttl_seconds=6 * 3600,
        manual_cooldown_seconds=60,
    )
    app = create_app(settings, update_service=svc)

    with TestClient(app) as client:
        # 1. Forced refresh failure after prior update_available success
        r_ok = client.get("/api/app/update-check")
        assert r_ok.status_code == 200
        assert r_ok.json()["status"] == "update_available"
        assert r_ok.json()["update_available"] is True
        assert r_ok.json()["download_url"] is not None
        assert calls == 1

        now = now + timedelta(seconds=65)
        should_fail = True
        r_fail = client.get("/api/app/update-check?force=true")
        assert r_fail.status_code == 200
        b_fail = r_fail.json()
        assert b_fail["status"] == "error"
        assert b_fail["update_available"] is False
        assert b_fail["download_url"] is None
        assert calls == 2

        now = now + timedelta(seconds=1)
        r_cd = client.get("/api/app/update-check")
        assert r_cd.status_code == 200
        assert r_cd.json()["status"] == "error"
        assert r_cd.json()["update_available"] is False
        r_cd_force = client.get("/api/app/update-check?force=true")
        assert r_cd_force.status_code == 200
        assert r_cd_force.json()["status"] == "error"
        assert calls == 2

        now = now + timedelta(seconds=65)
        should_fail = False
        r_rec = client.get("/api/app/update-check")
        assert r_rec.status_code == 200
        assert r_rec.json()["status"] == "update_available"
        assert r_rec.json()["update_available"] is True
        assert calls == 3

        # 2. Automatic refresh failure after 6h TTL expires (after prior up_to_date success)
        now = now + timedelta(seconds=65)
        tag_to_return = "v0.4.0"
        r_cur = client.get("/api/app/update-check?force=true")
        assert r_cur.status_code == 200
        assert r_cur.json()["status"] == "up_to_date"
        assert calls == 4

        now = now + timedelta(hours=6, seconds=1)
        should_fail = True
        r_ttl_fail = client.get("/api/app/update-check")
        assert r_ttl_fail.status_code == 200
        assert r_ttl_fail.json()["status"] == "error"
        assert r_ttl_fail.json()["update_available"] is False
        assert calls == 5

        now = now + timedelta(seconds=1)
        r_ttl_cd = client.get("/api/app/update-check")
        assert r_ttl_cd.status_code == 200
        assert r_ttl_cd.json()["status"] == "error"
        assert calls == 5

        now = now + timedelta(seconds=65)
        should_fail = False
        r_ttl_rec = client.get("/api/app/update-check")
        assert r_ttl_rec.status_code == 200
        assert r_ttl_rec.json()["status"] == "up_to_date"
        assert calls == 6
