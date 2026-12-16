from __future__ import annotations

from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient

from app.config import Settings
from app.security import find_raw_cookie_log_violations, require_local_action


def _build_secured_test_client() -> TestClient:
    app = FastAPI()
    app.state.settings = Settings(MOCK_MODE=True)

    @app.post("/guarded", dependencies=[Depends(require_local_action("test-action"))])
    def _guarded() -> dict[str, str]:
        return {"ok": "yes"}

    return TestClient(app, base_url="http://127.0.0.1:8000")


def test_require_local_action_allows_trusted_origin_and_matching_header() -> None:
    client = _build_secured_test_client()
    res = client.post(
        "/guarded",
        headers={
            "Origin": "http://127.0.0.1:8000",
            "X-Genshin-Companion-Action": "test-action",
            "Sec-Fetch-Site": "same-origin",
        },
    )
    assert res.status_code == 200
    assert res.json() == {"ok": "yes"}


def test_require_local_action_rejects_missing_or_wrong_action_header() -> None:
    client = _build_secured_test_client()
    for headers in (
        {"Origin": "http://127.0.0.1:8000"},
        {"Origin": "http://127.0.0.1:8000", "X-Genshin-Companion-Action": "updater"},
    ):
        res = client.post("/guarded", headers=headers)
        assert res.status_code == 403


def test_require_local_action_rejects_untrusted_origin_and_referer() -> None:
    client = _build_secured_test_client()
    bad_origin = client.post(
        "/guarded",
        headers={
            "Origin": "http://127.0.0.1:9999",
            "X-Genshin-Companion-Action": "test-action",
        },
    )
    assert bad_origin.status_code == 403

    bad_referer = client.post(
        "/guarded",
        headers={
            "Referer": "https://evil.example/form.html",
            "X-Genshin-Companion-Action": "test-action",
        },
    )
    assert bad_referer.status_code == 403


def test_require_local_action_rejects_cross_site_sec_fetch() -> None:
    client = _build_secured_test_client()
    res = client.post(
        "/guarded",
        headers={
            "Sec-Fetch-Site": "cross-site",
            "X-Genshin-Companion-Action": "test-action",
        },
    )
    assert res.status_code == 403


def test_raw_cookie_log_scanner_allows_bool_presence_and_flags_raw_values() -> None:
    safe_source = (
        "import logging\n"
        "logger = logging.getLogger(__name__)\n"
        "def f(ltoken_v2):\n"
        "    logger.info('Configured=%s', bool(ltoken_v2))\n"
    )
    assert find_raw_cookie_log_violations(safe_source) == []

    unsafe_source = (
        "import logging\n"
        "logger = logging.getLogger(__name__)\n"
        "def f(ltoken_v2, ltuid):\n"
        "    logger.warning(f'cookie={ltoken_v2}')\n"
        "    print(ltuid)\n"
    )
    assert find_raw_cookie_log_violations(unsafe_source) == [
        (4, "ltoken_v2"),
        (5, "ltuid"),
    ]
