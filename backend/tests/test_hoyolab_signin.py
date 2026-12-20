"""No browser profile, external HTTP or real sign-in is used by these tests."""

import asyncio
import os
import sqlite3
import sys
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
from pydantic import SecretStr

from app import paths
from app.config import Settings
from app.routers import settings_backup
from app.services import hoyolab_signin as signin

ROUTE = "/api/settings/sign-in"
TEST_TOKEN = "test-only-session-value"
SESSION = SecretStr(f"ltuid_v2=123456; ltoken_v2={TEST_TOKEN}; ltmid_v2=test-only")


@pytest.fixture
def private_client(client, tmp_path):
    client.app.state.env_file_path = tmp_path / ".env"
    return client


@pytest.mark.parametrize("remember", [True, False])
def test_connect_and_disconnect(private_client, monkeypatch, caplog, remember):
    client = private_client
    state = client.app.state
    monkeypatch.setattr(signin, "sign_in", AsyncMock(return_value=SESSION))
    response = client.post(ROUTE, json={"persist_cookies": True} if remember else {})
    assert response.status_code == 200
    assert response.json()["has_hoyolab_cookies"]
    assert response.json()["cookie_storage"] == ("env" if remember else "session")
    assert state.hoyolab_service.settings.get_hoyolab_cookies()["ltoken_v2"] == TEST_TOKEN
    assert TEST_TOKEN not in response.text
    assert TEST_TOKEN not in caplog.text
    assert state.env_file_path.exists() == remember
    if remember:
        if os.name == "nt":
            assert TEST_TOKEN not in state.env_file_path.read_text()
        assert Settings(_env_file=state.env_file_path).has_valid_cookie_pair()
    assert client.put("/api/settings", json={"clear_hoyolab_cookies": True}).is_success
    assert not state.settings.has_valid_cookie_pair()
    assert not Settings(_env_file=state.env_file_path).has_valid_cookie_pair()


@pytest.mark.parametrize(
    ("failure", "status"),
    [(signin.SignInCancelled, 400), (signin.SignInUnavailable, 503), (TimeoutError, 408)],
)
def test_failure_preserves_session_and_permits_retry(private_client, monkeypatch, failure, status):
    client = private_client
    state = client.app.state
    assert client.put("/api/settings", json={
        "cookie_header": "ltuid=987654; ltoken=old-test-session-token", "persist_cookies": True,
    }).is_success
    saved = state.env_file_path.read_bytes()
    previous = state.settings
    mock = AsyncMock(side_effect=[failure(TEST_TOKEN), SecretStr("incomplete"), SESSION])
    monkeypatch.setattr(signin, "sign_in", mock)
    for expected in (status, 422):
        response = client.post(ROUTE, json={})
        assert response.status_code == expected
        assert TEST_TOKEN not in response.text
        assert state.settings is previous
        assert state.env_file_path.read_bytes() == saved
    assert client.post(ROUTE, json={}).is_success
    assert state.settings.HOYOLAB_LTOKEN is None
    assert not Settings(_env_file=state.env_file_path).has_valid_cookie_pair()


def test_signin_requires_explicit_local_action_and_boolean(private_client, monkeypatch):
    login = AsyncMock()
    monkeypatch.setattr(signin, "sign_in", login)
    for headers in [{"Origin": "https://example.com"}, {"X-Genshin-Companion-Action": ""}]:
        assert private_client.post(ROUTE, json={}, headers=headers).status_code == 403
    for invalid in ({"persist_cookies": "true"}, {"url": "https://example.com"}):
        assert private_client.post(ROUTE, json=invalid).status_code == 422
    login.assert_not_called()


def test_single_window_and_disconnect_wins(private_client, monkeypatch):
    started, release = threading.Event(), threading.Event()

    async def delayed(disconnected):
        started.set()
        await asyncio.to_thread(release.wait, 5)
        return SESSION

    monkeypatch.setattr(signin, "sign_in", delayed)
    client = private_client
    with ThreadPoolExecutor(max_workers=1) as executor:
        pending = executor.submit(client.post, ROUTE, json={"persist_cookies": True})
        try:
            assert started.wait(3)
            assert client.post(ROUTE, json={}).status_code == 409
            assert client.put("/api/settings", json={"clear_hoyolab_cookies": True}).is_success
        finally:
            release.set()
        assert pending.result(timeout=5).status_code == 409
    assert not client.app.state.settings.has_valid_cookie_pair()


@pytest.mark.parametrize("outcome", ["success", "cancel", "timeout", "unavailable", "closed"])
async def test_private_pipe_lifecycle(tmp_path, monkeypatch, outcome):
    helper = tmp_path / "signin" / "CompanionSignIn.exe"
    helper.parent.mkdir()
    helper.touch()
    monkeypatch.setattr(paths, "get_bundle_root", lambda: tmp_path)
    monkeypatch.setattr(paths, "is_frozen", lambda: True)
    monkeypatch.setattr(signin, "sys", SimpleNamespace(platform="win32"))
    if outcome == "timeout":
        monkeypatch.setattr(signin, "TIMEOUT_SECONDS", 0)
    code = {"success": 0, "closed": 1, "unavailable": 2}.get(outcome)
    process = SimpleNamespace(
        poll=lambda: code, returncode=code, wait=lambda timeout: 1, stdin=None
    )
    folders: list[Path] = []

    def launch(path, folder, writer):
        assert path == helper and folder.is_dir()
        folders.append(folder)
        if outcome == "success":
            os.write(writer, SESSION.get_secret_value().encode())
        return process

    monkeypatch.setattr(signin, "_launch", launch)
    result = signin.sign_in(AsyncMock(return_value=outcome == "cancel"))
    if outcome == "success":
        assert await result == SESSION
    else:
        error = {"timeout": TimeoutError, "unavailable": signin.SignInUnavailable}.get(
            outcome, signin.SignInCancelled
        )
        with pytest.raises(error):
            await result
    assert len(folders) == 1 and not folders[0].exists()


def test_cancel_matches_only_one_window_and_waits_for_cleanup(private_client, monkeypatch):
    client = private_client
    opened, cleaned = threading.Event(), threading.Event()

    async def window(cancelled):
        opened.set()
        async with asyncio.timeout(5):
            while not await cancelled():
                await asyncio.sleep(0.01)
        cleaned.set()
        return SESSION

    monkeypatch.setattr(signin, "sign_in", window)
    attempt = {"attempt_id": str(uuid4())}
    early = {"attempt_id": str(uuid4())}
    cancel = ROUTE + "/cancel"
    assert client.post(cancel, params=early).status_code == 204
    assert client.post(ROUTE, params=early, json={}).status_code == 400
    assert not opened.is_set()
    with ThreadPoolExecutor(max_workers=1) as pool:
        pending = pool.submit(client.post, ROUTE, params=attempt, json={})
        assert opened.wait(3)
        assert client.post(cancel, params=attempt, headers={
            "X-Genshin-Companion-Action": ""
        }).status_code == 403
        assert client.post(cancel, params=early).status_code == 204
        assert not pending.done()
        assert client.post(cancel, params=attempt).status_code == 204
        assert cleaned.is_set()
        assert pending.result(timeout=3).status_code == 400
    assert not client.app.state.settings.has_valid_cookie_pair()
    monkeypatch.setattr(signin, "sign_in", AsyncMock(return_value=SESSION))
    assert client.post(ROUTE, params={"attempt_id": str(uuid4())}, json={}).is_success


@pytest.mark.parametrize("remember", [True, False])
@pytest.mark.parametrize("method", ["signin", "firefox"])
def test_storage_change_supersedes_pending_connection(
    private_client, monkeypatch, remember, method
):
    client = private_client
    state = client.app.state
    assert client.put("/api/settings", json={
        "cookie_header": "ltuid=987654; ltoken=old-test-session-token",
        "persist_cookies": remember,
    }).is_success
    previous = state.settings.get_hoyolab_cookies()
    generation = state.settings_generation
    started, release = threading.Event(), threading.Event()

    def delayed_import(browser):
        started.set()
        assert release.wait(5)
        return {"ltuid_v2": "123456", "ltoken_v2": TEST_TOKEN}

    async def delayed_signin(cancelled):
        await asyncio.to_thread(delayed_import, None)
        return SESSION

    monkeypatch.setattr(signin, "sign_in", delayed_signin)
    monkeypatch.setattr(settings_backup, "_read_hoyolab_browser_cookies", delayed_import)
    route = ROUTE if method == "signin" else "/api/settings/import-browser-cookies"
    body = {"persist_cookies": remember}
    if method == "firefox":
        body["browser"] = method
    with ThreadPoolExecutor(max_workers=1) as pool:
        pending = pool.submit(client.post, route, json=body)
        try:
            assert started.wait(3)
            result = client.put("/api/settings", json={"persist_cookies": not remember})
            assert result.status_code == 200
            assert result.json()["cookie_storage"] == ("session" if remember else "env")
            saved = state.env_file_path.read_bytes()
        finally:
            release.set()
        assert pending.result(timeout=3).status_code == 409
    assert state.settings_generation == generation + 1
    assert state.settings.get_hoyolab_cookies() == previous
    assert state.hoyolab_service.settings.get_hoyolab_cookies() == previous
    assert state.env_file_path.read_bytes() == saved
    reloaded = Settings(_env_file=state.env_file_path)
    assert reloaded.get_hoyolab_cookies() == ({} if remember else previous)


@pytest.mark.parametrize("suffix", ["", "_v2"])
def test_firefox_skips_malformed_profile_without_replacing_session(
    private_client, monkeypatch, tmp_path, suffix
):
    client = private_client
    state = client.app.state
    assert client.put("/api/settings", json={
        "cookie_header": "ltuid=987654; ltoken=old-test-session-token", "persist_cookies": True,
    }).is_success
    previous = state.settings
    generation = state.settings_generation
    saved = state.env_file_path.read_bytes()
    profiles = []
    monkeypatch.setitem(sys.modules, "rookiepy", SimpleNamespace())
    monkeypatch.setattr(settings_backup, "_discover_firefox_cookie_dbs", lambda _: profiles)

    def add_profile(token):
        path = tmp_path / f"profile-{len(profiles)}.sqlite"
        with sqlite3.connect(path) as db:
            db.execute("CREATE TABLE moz_cookies(host, name, value, expiry, originAttributes)")
            db.executemany(
                "INSERT INTO moz_cookies VALUES ('.hoyolab.com', ?, ?, 4102444800, '')",
                [(f"ltuid{suffix}", "123456"), (f"ltoken{suffix}", token)],
            )
        db.close()
        profiles.append(path)

    add_profile("x")
    route = "/api/settings/import-browser-cookies"
    assert client.post(route, json={"browser": "firefox"}).status_code == 422
    assert state.settings is previous
    assert state.settings_generation == generation
    assert state.env_file_path.read_bytes() == saved
    add_profile(TEST_TOKEN)
    assert client.post(route, json={"browser": "firefox"}).is_success
    assert state.settings.get_hoyolab_cookies()[f"ltoken{suffix}"] == TEST_TOKEN
