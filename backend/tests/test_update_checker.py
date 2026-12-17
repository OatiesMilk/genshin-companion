"""Offline tests for GitHub Releases update checker service and endpoint."""

from __future__ import annotations

import ctypes
import hashlib
import sys
import time
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from pathlib import Path

from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app
from app.services import updates as updates_mod
from app.services.updates import (
    UpdateCheckService,
    is_newer_version,
    is_safe_github_url,
    is_safe_installer_filename,
    is_valid_github_repo,
    parse_semver,
    parse_sha256sums,
    pick_checksum_asset,
    pick_release_download,
)

UPDATER_HEADERS = {"X-Genshin-Companion-Action": "updater"}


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
    with TestClient(app_unconf, base_url="http://127.0.0.1:8000") as client:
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
    with TestClient(app_mock, base_url="http://127.0.0.1:8000") as client:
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

    with TestClient(app, base_url="http://127.0.0.1:8000") as client:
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

    with TestClient(app, base_url="http://127.0.0.1:8000") as client:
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

    with TestClient(app, base_url="http://127.0.0.1:8000") as client:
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


def _wait_for_install_state(
    client: TestClient,
    expected: set[str],
    *,
    timeout_s: float = 3.0,
) -> dict[str, object]:
    deadline = time.monotonic() + timeout_s
    last: dict[str, object] = {}
    while time.monotonic() < deadline:
        res = client.get("/api/app/update-status")
        assert res.status_code == 200
        last = res.json()
        if str(last.get("state")) in expected:
            return last
        time.sleep(0.02)
    raise AssertionError(f"Timed out waiting for state in {expected}; last={last}")


def test_sha256sums_parser_and_safe_filename_validation() -> None:
    assert is_safe_installer_filename("GenshinCompanion-Setup-0.5.0.exe") is True
    assert is_safe_installer_filename("installer-0.5.0.exe") is True
    assert is_safe_installer_filename("../GenshinCompanion-Setup-0.5.0.exe") is False
    assert is_safe_installer_filename(r"sub\GenshinCompanion-Setup-0.5.0.exe") is False
    assert is_safe_installer_filename("GenshinCompanion-0.5.0-portable.zip") is False
    assert is_safe_installer_filename("random.exe") is False
    assert is_safe_installer_filename(None) is False

    setup_hash = "a" * 64
    zip_hash = "b" * 64
    checksums_text = (
        f"# release checksums\n"
        f"{zip_hash}  ./GenshinCompanion-0.5.0-windows-portable.zip\n"
        f"{setup_hash.upper()} *GenshinCompanion-Setup-0.5.0.exe\n"
        "not-hex  GenshinCompanion-Setup-0.5.0.exe\n"
    )
    assert (
        parse_sha256sums(checksums_text, "GenshinCompanion-Setup-0.5.0.exe")
        == setup_hash
    )
    assert parse_sha256sums(checksums_text, "missing.exe") is None

    checksum_url = pick_checksum_asset(
        [
            {
                "name": "SHA256SUMS.txt",
                "browser_download_url": "https://github.com/oatie/gc/releases/download/v0.5.0/SHA256SUMS.txt",
            },
            {
                "name": "GenshinCompanion-Setup-0.5.0.exe",
                "browser_download_url": "https://github.com/oatie/gc/releases/download/v0.5.0/GenshinCompanion-Setup-0.5.0.exe",
            },
        ]
    )
    assert (
        checksum_url
        == "https://github.com/oatie/gc/releases/download/v0.5.0/SHA256SUMS.txt"
    )
    assert (
        pick_checksum_asset(
            [
                {
                    "name": "SHA256SUMS.txt",
                    "browser_download_url": "https://evil.example.com/SHA256SUMS.txt",
                }
            ]
        )
        is None
    )


def test_in_app_update_download_verify_and_apply_happy_path(tmp_path: Path) -> None:
    payload_bytes = b"MZ-fake-inno-setup-installer-v0.5.0" * 64
    expected_sha256 = hashlib.sha256(payload_bytes).hexdigest()
    asset_name = "GenshinCompanion-Setup-0.5.0.exe"
    updates_dir = tmp_path / "updates"
    install_dir = tmp_path / "InstalledApp"
    install_dir.mkdir(parents=True)

    launched_cmds: list[list[str]] = []
    shutdown_calls = 0

    async def fake_fetcher(_url: str) -> dict[str, object]:
        return {
            "tag_name": "v0.5.0",
            "html_url": "https://github.com/OatiesMilk/genshin-companion/releases/tag/v0.5.0",
            "assets": [
                {
                    "name": asset_name,
                    "browser_download_url": (
                        "https://github.com/OatiesMilk/genshin-companion/releases/download/"
                        f"v0.5.0/{asset_name}"
                    ),
                },
                {
                    "name": "SHA256SUMS.txt",
                    "browser_download_url": (
                        "https://github.com/OatiesMilk/genshin-companion/releases/download/"
                        "v0.5.0/SHA256SUMS.txt"
                    ),
                },
            ],
        }

    async def fake_text_fetcher(_url: str) -> str:
        return f"{expected_sha256} *{asset_name}\n"

    async def fake_stream_fetcher(_url: str) -> tuple[int, AsyncIterator[bytes]]:
        async def _chunks() -> AsyncIterator[bytes]:
            mid = len(payload_bytes) // 2
            yield payload_bytes[:mid]
            yield payload_bytes[mid:]

        return len(payload_bytes), _chunks()

    def fake_shutdown() -> None:
        nonlocal shutdown_calls
        shutdown_calls += 1

    settings = Settings(
        _env_file=None,
        MOCK_MODE=False,
        GITHUB_REPO="OatiesMilk/genshin-companion",
        DATABASE_PATH=str(tmp_path / "upd_happy.db"),
    )
    svc = UpdateCheckService(
        settings,
        current_version="0.4.1",
        fetcher=fake_fetcher,
        text_fetcher=fake_text_fetcher,
        stream_fetcher=fake_stream_fetcher,
        updates_dir=updates_dir,
        install_mode_resolver=lambda: "installed",
        install_dir_resolver=lambda: install_dir,
        installer_launcher=launched_cmds.append,
        shutdown_trigger=fake_shutdown,
    )
    app = create_app(settings, update_service=svc)

    with TestClient(app, base_url="http://127.0.0.1:8000") as client:
        check = client.get("/api/app/update-check")
        assert check.status_code == 200
        body = check.json()
        assert body["can_auto_update"] is True
        assert body["install_mode"] == "installed"
        assert body["checksum_available"] is True

        dl = client.post("/api/app/update-download", headers=UPDATER_HEADERS)
        assert dl.status_code == 200
        assert dl.json()["state"] in ("downloading", "verifying", "ready")
        assert dl.json()["server_instance_id"]

        ready = _wait_for_install_state(client, {"ready"})
        assert ready["progress_percent"] == 100.0
        assert ready["downloaded_bytes"] == len(payload_bytes)
        staged_file = updates_dir / asset_name
        assert staged_file.is_file()
        assert staged_file.read_bytes() == payload_bytes

        apply_res = client.post("/api/app/update-apply", headers=UPDATER_HEADERS)
        assert apply_res.status_code == 200
        assert apply_res.json()["state"] == "installing"
        assert launched_cmds == [
            [
                str(staged_file.resolve()),
                "/SILENT",
                "/NORESTART",
                f"/DIR={install_dir.resolve()}",
                "/AUTOSTART=1",
            ]
        ]

        deadline = time.monotonic() + 2.0
        while shutdown_calls == 0 and time.monotonic() < deadline:
            time.sleep(0.05)
        assert shutdown_calls == 1


def test_in_app_update_rejects_checksum_mismatch_and_deletes_part_file(
    tmp_path: Path,
) -> None:
    payload_bytes = b"corrupted-installer-bytes"
    wrong_hash = "0" * 64
    asset_name = "GenshinCompanion-Setup-0.5.0.exe"
    updates_dir = tmp_path / "updates"

    async def fake_fetcher(_url: str) -> dict[str, object]:
        return {
            "tag_name": "v0.5.0",
            "html_url": "https://github.com/OatiesMilk/genshin-companion/releases/tag/v0.5.0",
            "assets": [
                {
                    "name": asset_name,
                    "browser_download_url": (
                        "https://github.com/OatiesMilk/genshin-companion/releases/download/"
                        f"v0.5.0/{asset_name}"
                    ),
                },
                {
                    "name": "SHA256SUMS.txt",
                    "browser_download_url": (
                        "https://github.com/OatiesMilk/genshin-companion/releases/download/"
                        "v0.5.0/SHA256SUMS.txt"
                    ),
                },
            ],
        }

    async def fake_text_fetcher(_url: str) -> str:
        return f"{wrong_hash}  {asset_name}\n"

    async def fake_stream_fetcher(_url: str) -> tuple[int, AsyncIterator[bytes]]:
        async def _chunks() -> AsyncIterator[bytes]:
            yield payload_bytes

        return len(payload_bytes), _chunks()

    settings = Settings(
        _env_file=None,
        MOCK_MODE=False,
        GITHUB_REPO="OatiesMilk/genshin-companion",
        DATABASE_PATH=str(tmp_path / "upd_badhash.db"),
    )
    svc = UpdateCheckService(
        settings,
        current_version="0.4.1",
        fetcher=fake_fetcher,
        text_fetcher=fake_text_fetcher,
        stream_fetcher=fake_stream_fetcher,
        updates_dir=updates_dir,
        install_mode_resolver=lambda: "installed",
        install_dir_resolver=lambda: tmp_path,
        installer_launcher=lambda _cmd: None,
        shutdown_trigger=lambda: None,
    )
    app = create_app(settings, update_service=svc)

    with TestClient(app, base_url="http://127.0.0.1:8000") as client:
        assert client.post("/api/app/update-download", headers=UPDATER_HEADERS).status_code == 200
        err_status = _wait_for_install_state(client, {"error"})
        assert "SHA-256" in str(err_status["message"])
        assert not (updates_dir / asset_name).exists()
        assert list(updates_dir.glob("*.part")) == []

        apply_res = client.post("/api/app/update-apply", headers=UPDATER_HEADERS)
        assert apply_res.status_code == 409


def test_in_app_update_rejects_toctou_tampering_before_apply(tmp_path: Path) -> None:
    payload_bytes = b"valid-setup-bytes" * 10
    expected_sha256 = hashlib.sha256(payload_bytes).hexdigest()
    asset_name = "GenshinCompanion-Setup-0.5.0.exe"
    updates_dir = tmp_path / "updates"
    launched_cmds: list[list[str]] = []

    async def fake_fetcher(_url: str) -> dict[str, object]:
        return {
            "tag_name": "v0.5.0",
            "assets": [
                {
                    "name": asset_name,
                    "browser_download_url": (
                        "https://github.com/OatiesMilk/genshin-companion/releases/download/"
                        f"v0.5.0/{asset_name}"
                    ),
                },
                {
                    "name": "SHA256SUMS.txt",
                    "browser_download_url": (
                        "https://github.com/OatiesMilk/genshin-companion/releases/download/"
                        "v0.5.0/SHA256SUMS.txt"
                    ),
                },
            ],
        }

    async def fake_text_fetcher(_url: str) -> str:
        return f"{expected_sha256} {asset_name}\n"

    async def fake_stream_fetcher(_url: str) -> tuple[int, AsyncIterator[bytes]]:
        async def _chunks() -> AsyncIterator[bytes]:
            yield payload_bytes

        return len(payload_bytes), _chunks()

    settings = Settings(
        _env_file=None,
        MOCK_MODE=False,
        GITHUB_REPO="OatiesMilk/genshin-companion",
        DATABASE_PATH=str(tmp_path / "upd_toctou.db"),
    )
    svc = UpdateCheckService(
        settings,
        current_version="0.4.1",
        fetcher=fake_fetcher,
        text_fetcher=fake_text_fetcher,
        stream_fetcher=fake_stream_fetcher,
        updates_dir=updates_dir,
        install_mode_resolver=lambda: "installed",
        install_dir_resolver=lambda: tmp_path,
        installer_launcher=launched_cmds.append,
        shutdown_trigger=lambda: None,
    )
    app = create_app(settings, update_service=svc)

    with TestClient(app, base_url="http://127.0.0.1:8000") as client:
        assert client.post("/api/app/update-download", headers=UPDATER_HEADERS).status_code == 200
        _wait_for_install_state(client, {"ready"})

        # Simulate external tampering before user clicks Restart & Install
        staged_file = updates_dir / asset_name
        staged_file.write_bytes(b"tampered!")

        apply_res = client.post("/api/app/update-apply", headers=UPDATER_HEADERS)
        assert apply_res.status_code == 409
        assert "integrity" in apply_res.json()["detail"].lower()
        assert launched_cmds == []
        assert not staged_file.exists()


def test_in_app_update_rejects_unsafe_redirect_host(
    tmp_path: Path,
    monkeypatch,
) -> None:
    import httpx

    asset_name = "GenshinCompanion-Setup-0.5.0.exe"
    updates_dir = tmp_path / "updates"

    async def fake_fetcher(_url: str) -> dict[str, object]:
        return {
            "tag_name": "v0.5.0",
            "assets": [
                {
                    "name": asset_name,
                    "browser_download_url": (
                        "https://github.com/OatiesMilk/genshin-companion/releases/download/"
                        f"v0.5.0/{asset_name}"
                    ),
                },
                {
                    "name": "SHA256SUMS.txt",
                    "browser_download_url": (
                        "https://github.com/OatiesMilk/genshin-companion/releases/download/"
                        "v0.5.0/SHA256SUMS.txt"
                    ),
                },
            ],
        }

    class _FakeRedirectStream:
        def __init__(self, url: str) -> None:
            self._url = url

        async def __aenter__(self) -> httpx.Response:
            return httpx.Response(
                302,
                headers={"Location": "https://evil.example.com/SHA256SUMS.txt"},
                request=httpx.Request("GET", self._url),
            )

        async def __aexit__(self, *_args: object) -> None:
            return None

    class _FakeRedirectClient:
        def __init__(self, **_kwargs: object) -> None:
            pass

        async def __aenter__(self) -> _FakeRedirectClient:
            return self

        async def __aexit__(self, *_args: object) -> None:
            return None

        async def get(self, url: str, **_kwargs: object) -> httpx.Response:
            return httpx.Response(
                302,
                headers={"Location": "https://evil.example.com/SHA256SUMS.txt"},
                request=httpx.Request("GET", url),
            )

        def stream(self, _method: str, url: str, **_kwargs: object) -> _FakeRedirectStream:
            return _FakeRedirectStream(url)

    monkeypatch.setattr(httpx, "AsyncClient", _FakeRedirectClient)

    settings = Settings(
        _env_file=None,
        MOCK_MODE=False,
        GITHUB_REPO="OatiesMilk/genshin-companion",
        DATABASE_PATH=str(tmp_path / "upd_redir.db"),
    )
    svc = UpdateCheckService(
        settings,
        current_version="0.4.1",
        fetcher=fake_fetcher,
        updates_dir=updates_dir,
        install_mode_resolver=lambda: "installed",
        install_dir_resolver=lambda: tmp_path,
        installer_launcher=lambda _cmd: None,
        shutdown_trigger=lambda: None,
    )
    app = create_app(settings, update_service=svc)

    with TestClient(app, base_url="http://127.0.0.1:8000") as client:
        assert client.post("/api/app/update-download", headers=UPDATER_HEADERS).status_code == 200
        err = _wait_for_install_state(client, {"error"})
        assert "redirect" in str(err["message"]).lower()
        assert not (updates_dir / asset_name).exists()


def test_in_app_update_disabled_in_portable_and_dev_modes(tmp_path: Path) -> None:
    asset_name = "GenshinCompanion-Setup-0.5.0.exe"

    async def fake_fetcher(_url: str) -> dict[str, object]:
        return {
            "tag_name": "v0.5.0",
            "assets": [
                {
                    "name": asset_name,
                    "browser_download_url": (
                        "https://github.com/OatiesMilk/genshin-companion/releases/download/"
                        f"v0.5.0/{asset_name}"
                    ),
                },
                {
                    "name": "SHA256SUMS.txt",
                    "browser_download_url": (
                        "https://github.com/OatiesMilk/genshin-companion/releases/download/"
                        "v0.5.0/SHA256SUMS.txt"
                    ),
                },
            ],
        }

    for mode in ("portable", "dev"):
        settings = Settings(
            _env_file=None,
            MOCK_MODE=False,
            GITHUB_REPO="OatiesMilk/genshin-companion",
            DATABASE_PATH=str(tmp_path / f"upd_{mode}.db"),
        )
        svc = UpdateCheckService(
            settings,
            current_version="0.4.1",
            fetcher=fake_fetcher,
            install_mode_resolver=lambda m=mode: m,  # type: ignore[misc]
        )
        app = create_app(settings, update_service=svc)
        with TestClient(app, base_url="http://127.0.0.1:8000") as client:
            check = client.get("/api/app/update-check")
            assert check.status_code == 200
            assert check.json()["update_available"] is True
            assert check.json()["can_auto_update"] is False
            assert check.json()["install_mode"] == mode

            dl = client.post("/api/app/update-download", headers=UPDATER_HEADERS)
            assert dl.status_code == 409


def test_in_app_update_blocks_untrusted_origins_and_simple_form_posts(
    tmp_path: Path,
    monkeypatch,
) -> None:
    payload_bytes = b"MZ-csrf-test-setup" * 16
    expected_sha256 = hashlib.sha256(payload_bytes).hexdigest()
    asset_name = "GenshinCompanion-Setup-0.5.0.exe"
    updates_dir = tmp_path / "updates"
    launched_cmds: list[list[str]] = []
    shutdown_calls = 0
    stream_calls = 0

    async def fake_fetcher(_url: str) -> dict[str, object]:
        return {
            "tag_name": "v0.5.0",
            "assets": [
                {
                    "name": asset_name,
                    "browser_download_url": (
                        "https://github.com/OatiesMilk/genshin-companion/releases/download/"
                        f"v0.5.0/{asset_name}"
                    ),
                },
                {
                    "name": "SHA256SUMS.txt",
                    "browser_download_url": (
                        "https://github.com/OatiesMilk/genshin-companion/releases/download/"
                        "v0.5.0/SHA256SUMS.txt"
                    ),
                },
            ],
        }

    async def fake_text_fetcher(_url: str) -> str:
        return f"{expected_sha256} *{asset_name}\n"

    async def fake_stream_fetcher(_url: str) -> tuple[int, AsyncIterator[bytes]]:
        nonlocal stream_calls
        stream_calls += 1

        async def _chunks() -> AsyncIterator[bytes]:
            yield payload_bytes

        return len(payload_bytes), _chunks()

    def fake_shutdown() -> None:
        nonlocal shutdown_calls
        shutdown_calls += 1

    settings = Settings(
        _env_file=None,
        MOCK_MODE=False,
        GITHUB_REPO="OatiesMilk/genshin-companion",
        DATABASE_PATH=str(tmp_path / "upd_csrf.db"),
    )
    svc = UpdateCheckService(
        settings,
        current_version="0.4.1",
        fetcher=fake_fetcher,
        text_fetcher=fake_text_fetcher,
        stream_fetcher=fake_stream_fetcher,
        updates_dir=updates_dir,
        install_mode_resolver=lambda: "installed",
        install_dir_resolver=lambda: tmp_path,
        installer_launcher=launched_cmds.append,
        shutdown_trigger=fake_shutdown,
    )
    app = create_app(settings, update_service=svc)

    with TestClient(app, base_url="http://127.0.0.1:8000") as client:
        # 1. Cross-port form POST, null origin, and missing header fail before side effects
        for bad_headers in (
            {"Origin": "http://127.0.0.1:53177"},
            {"Origin": "null"},
            {"Origin": "http://127.0.0.1:8000"},
            {"Referer": "http://127.0.0.1:53177/evil.html", **UPDATER_HEADERS},
            {"Origin": "http://127.0.0.1:53177", **UPDATER_HEADERS},
            {"Origin": "http://127.0.0.1:8000", "Sec-Fetch-Site": "cross-site", **UPDATER_HEADERS},
        ):
            r_dl = client.post("/api/app/update-download", data={"x": "1"}, headers=bad_headers)
            assert r_dl.status_code == 403
            r_apply = client.post("/api/app/update-apply", data={"x": "1"}, headers=bad_headers)
            assert r_apply.status_code == 403

        assert stream_calls == 0
        assert launched_cmds == []
        assert shutdown_calls == 0

        # 2. When frozen, even Vite dev port 5173 is rejected while exact dashboard origin passes
        from app import paths as app_paths

        monkeypatch.setattr(app_paths, "is_frozen", lambda: True)
        r_dev_port = client.post(
            "/api/app/update-download",
            headers={"Origin": "http://localhost:5173", **UPDATER_HEADERS},
        )
        assert r_dev_port.status_code == 403
        assert stream_calls == 0

        r_ok_dl = client.post(
            "/api/app/update-download",
            headers={"Origin": "http://127.0.0.1:8000", **UPDATER_HEADERS},
        )
        assert r_ok_dl.status_code == 200
        _wait_for_install_state(client, {"ready"})
        assert stream_calls == 1

        # Cross-port POST to apply once ready must still return 403 with zero side effects
        r_bad_apply = client.post(
            "/api/app/update-apply",
            data={"x": "1"},
            headers={"Origin": "http://127.0.0.1:53177"},
        )
        assert r_bad_apply.status_code == 403
        assert launched_cmds == []
        assert shutdown_calls == 0

        # Legitimate same-origin apply with custom dashboard header succeeds
        r_ok_apply = client.post(
            "/api/app/update-apply",
            headers={"Origin": "http://127.0.0.1:8000", **UPDATER_HEADERS},
        )
        assert r_ok_apply.status_code == 200
        assert r_ok_apply.json()["state"] == "installing"


def test_in_app_update_locked_staged_file_returns_409_and_recovers(
    tmp_path: Path,
    monkeypatch,
) -> None:
    payload_bytes = b"MZ-locked-file-repro" * 32
    expected_sha256 = hashlib.sha256(payload_bytes).hexdigest()
    asset_name = "GenshinCompanion-Setup-0.5.0.exe"
    updates_dir = tmp_path / "updates"
    launched_cmds: list[list[str]] = []
    shutdown_calls = 0

    async def fake_fetcher(_url: str) -> dict[str, object]:
        return {
            "tag_name": "v0.5.0",
            "assets": [
                {
                    "name": asset_name,
                    "browser_download_url": (
                        "https://github.com/OatiesMilk/genshin-companion/releases/download/"
                        f"v0.5.0/{asset_name}"
                    ),
                },
                {
                    "name": "SHA256SUMS.txt",
                    "browser_download_url": (
                        "https://github.com/OatiesMilk/genshin-companion/releases/download/"
                        "v0.5.0/SHA256SUMS.txt"
                    ),
                },
            ],
        }

    async def fake_text_fetcher(_url: str) -> str:
        return f"{expected_sha256} *{asset_name}\n"

    async def fake_stream_fetcher(_url: str) -> tuple[int, AsyncIterator[bytes]]:
        async def _chunks() -> AsyncIterator[bytes]:
            yield payload_bytes

        return len(payload_bytes), _chunks()

    def fake_shutdown() -> None:
        nonlocal shutdown_calls
        shutdown_calls += 1

    settings = Settings(
        _env_file=None,
        MOCK_MODE=False,
        GITHUB_REPO="OatiesMilk/genshin-companion",
        DATABASE_PATH=str(tmp_path / "upd_locked.db"),
    )
    svc = UpdateCheckService(
        settings,
        current_version="0.4.1",
        fetcher=fake_fetcher,
        text_fetcher=fake_text_fetcher,
        stream_fetcher=fake_stream_fetcher,
        updates_dir=updates_dir,
        install_mode_resolver=lambda: "installed",
        install_dir_resolver=lambda: tmp_path,
        installer_launcher=launched_cmds.append,
        shutdown_trigger=fake_shutdown,
    )
    app = create_app(settings, update_service=svc)

    with TestClient(app, base_url="http://127.0.0.1:8000", raise_server_exceptions=False) as client:
        assert (
            client.post("/api/app/update-download", headers=UPDATER_HEADERS).status_code
            == 200
        )
        _wait_for_install_state(client, {"ready"})
        staged_file = updates_dir / asset_name
        assert staged_file.is_file()

        if sys.platform == "win32":
            from ctypes import wintypes

            kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
            kernel32.CreateFileW.argtypes = [
                wintypes.LPCWSTR,
                wintypes.DWORD,
                wintypes.DWORD,
                wintypes.LPVOID,
                wintypes.DWORD,
                wintypes.DWORD,
                wintypes.HANDLE,
            ]
            kernel32.CreateFileW.restype = wintypes.HANDLE
            kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
            kernel32.CloseHandle.restype = wintypes.BOOL

            invalid_handle_value = wintypes.HANDLE(-1).value
            generic_read = 0x80000000
            open_existing = 3
            handle = kernel32.CreateFileW(
                str(staged_file),
                generic_read,
                0,
                None,
                open_existing,
                0,
                None,
            )
            assert handle != invalid_handle_value
            try:
                locked_res = client.post("/api/app/update-apply", headers=UPDATER_HEADERS)
                assert locked_res.status_code == 409
            finally:
                kernel32.CloseHandle(handle)
        else:
            real_sha = updates_mod._sha256_file
            monkeypatch.setattr(
                updates_mod,
                "_sha256_file",
                lambda _p: (_ for _ in ()).throw(PermissionError("locked")),
            )
            locked_res = client.post("/api/app/update-apply", headers=UPDATER_HEADERS)
            assert locked_res.status_code == 409
            monkeypatch.setattr(updates_mod, "_sha256_file", real_sha)

        assert launched_cmds == []
        assert shutdown_calls == 0
        status_after_fail = client.get("/api/app/update-status").json()
        assert status_after_fail["state"] == "error"

        # Clean recovery: re-download -> ready -> apply succeeds
        assert (
            client.post("/api/app/update-download", headers=UPDATER_HEADERS).status_code
            == 200
        )
        _wait_for_install_state(client, {"ready"})
        recovered = client.post("/api/app/update-apply", headers=UPDATER_HEADERS)
        assert recovered.status_code == 200
        assert recovered.json()["state"] == "installing"
        assert len(launched_cmds) == 1


def test_frozen_mode_pins_github_repo_and_url_prefix_check(
    tmp_path: Path,
    monkeypatch,
) -> None:
    """P1-3 regression: frozen builds ignore GITHUB_REPO override and restrict github.com paths."""
    from app import paths as app_paths

    monkeypatch.setattr(app_paths, "is_frozen", lambda: True)
    settings = Settings(
        _env_file=None,
        MOCK_MODE=False,
        GITHUB_REPO="attacker/evil-repo",
        DATABASE_PATH=str(tmp_path / "frozen_repo.db"),
    )
    assert settings.effective_github_repo == "OatiesMilk/genshin-companion"

    seen_urls: list[str] = []

    async def fake_fetcher(url: str) -> dict[str, object]:
        seen_urls.append(url)
        return {
            "tag_name": "v0.9.0",
            "html_url": "https://github.com/OatiesMilk/genshin-companion/releases/tag/v0.9.0",
            "assets": [
                {
                    "name": "GenshinCompanion-Setup-0.9.0.exe",
                    "browser_download_url": (
                        "https://github.com/OatiesMilk/genshin-companion/releases/download/"
                        "v0.9.0/GenshinCompanion-Setup-0.9.0.exe"
                    ),
                },
                {
                    "name": "SHA256SUMS.txt",
                    "browser_download_url": (
                        "https://github.com/OatiesMilk/genshin-companion/releases/download/"
                        "v0.9.0/SHA256SUMS.txt"
                    ),
                },
            ],
        }

    svc = UpdateCheckService(
        settings,
        current_version="0.4.4",
        fetcher=fake_fetcher,
        install_mode_resolver=lambda: "installed",
    )
    app = create_app(settings, update_service=svc)
    with TestClient(app, base_url="http://127.0.0.1:8000") as client:
        res = client.get("/api/app/update-check")
        assert res.status_code == 200
        assert res.json()["repo"] == "OatiesMilk/genshin-companion"
        assert seen_urls == [
            "https://api.github.com/repos/OatiesMilk/genshin-companion/releases/latest"
        ]

    assert is_safe_github_url(
        "https://github.com/OatiesMilk/genshin-companion/releases/download/v0.9.0/Setup.exe",
        repo="OatiesMilk/genshin-companion",
    )
    assert not is_safe_github_url(
        "https://github.com/attacker/evil/releases/download/v0.9.0/Setup.exe",
        repo="OatiesMilk/genshin-companion",
    )
    assert not is_safe_github_url(
        "https://github.com/OatiesMilk/genshin-companion/releases/tag/v0.9.0\nX-Test: 1",
        repo="OatiesMilk/genshin-companion",
    )
    assert not is_safe_github_url(
        "https://github.com/OatiesMilk/genshin-companion/releases/tag/v0.9.0 bad",
        repo="OatiesMilk/genshin-companion",
    )


def test_updater_streams_reject_oversized_metadata_and_checksums(tmp_path: Path) -> None:
    """P2-6 regression: metadata/checksum streams abort before buffering oversized bodies."""
    import asyncio

    import httpx
    import pytest

    from app.services import updates as updates_mod
    from app.services.updates import UpdateInstallError

    settings = Settings(
        _env_file=None,
        MOCK_MODE=False,
        GITHUB_REPO="OatiesMilk/genshin-companion",
        DATABASE_PATH=str(tmp_path / "stream_caps.db"),
    )
    svc = UpdateCheckService(settings)

    class _FakeStreamResp:
        def __init__(self, body: bytes) -> None:
            self.status_code = 200
            self.headers: dict[str, str] = {}
            self._body = body

        def raise_for_status(self) -> None:
            return None

        async def aiter_bytes(self, _chunk_size: int = 65536):
            yield self._body

        async def __aenter__(self):
            return self

        async def __aexit__(self, *_args):
            return None

    class _OversizedClient:
        def __init__(self, body: bytes) -> None:
            self._body = body

        async def __aenter__(self):
            return self

        async def __aexit__(self, *_args):
            return None

        def stream(self, _method: str, _url: str, **_kwargs):
            return _FakeStreamResp(self._body)

    orig_client = httpx.AsyncClient
    try:
        httpx.AsyncClient = lambda **_kw: _OversizedClient(  # type: ignore[misc, assignment]
            b"x" * (updates_mod._MAX_RELEASE_JSON_BYTES + 1)
        )
        with pytest.raises(UpdateInstallError, match="maximum allowed size"):
            asyncio.run(
                svc._fetch_release_json(
                    "https://api.github.com/repos/OatiesMilk/genshin-companion/releases/latest"
                )
            )

        httpx.AsyncClient = lambda **_kw: _OversizedClient(  # type: ignore[misc, assignment]
            b"y" * (updates_mod._MAX_CHECKSUM_BYTES + 1)
        )
        with pytest.raises(UpdateInstallError, match="maximum allowed size"):
            asyncio.run(
                svc._fetch_text_with_safe_redirects(
                    "https://github.com/OatiesMilk/genshin-companion/releases/download/"
                    "v0.5.0/SHA256SUMS.txt"
                )
            )
    finally:
        httpx.AsyncClient = orig_client  # type: ignore[misc]
