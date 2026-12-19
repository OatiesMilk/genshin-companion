"""No browser profile, external HTTP or real sign-in is used by these tests."""

import asyncio
import os
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from pydantic import SecretStr

from app import paths
from app.config import Settings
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
