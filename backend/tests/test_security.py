from __future__ import annotations

from pathlib import Path

import pytest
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


def test_dns_rebinding_rejected_across_http_and_ws(tmp_path: Path) -> None:
    """P0-1 regression: non-loopback Host headers must never bypass LocalSecurityMiddleware."""
    from fastapi.testclient import TestClient
    from starlette.websockets import WebSocketDisconnect

    from app.config import Settings
    from app.main import create_app

    settings = Settings(MOCK_MODE=True, DATABASE_PATH=str(tmp_path / "dns_rebind.db"))
    app = create_app(settings)

    with TestClient(app, base_url="http://127.0.0.1:8000") as client:
        rebound_headers = {
            "Host": "rebind.evil.example:8000",
            "Origin": "http://rebind.evil.example:8000",
            "Sec-Fetch-Site": "same-origin",
        }
        assert (
            client.post(
                "/api/app/update-download",
                headers={**rebound_headers, "X-Genshin-Companion-Action": "updater"},
            ).status_code
            == 403
        )
        assert (
            client.put(
                "/api/settings",
                json={"monitor_index": 2},
                headers={**rebound_headers, "X-Genshin-Companion-Action": "api"},
            ).status_code
            == 403
        )
        assert client.get("/api/backup/export", headers=rebound_headers).status_code == 403
        assert client.get("/api/health", headers=rebound_headers).status_code == 403
        assert client.get("/api/health", headers={"Host": "testserver"}).status_code == 403

        with (
            pytest.raises(WebSocketDisconnect),
            client.websocket_connect(
                "/ws",
                headers={
                    "Host": "rebind.evil.example:8000",
                    "Origin": "http://rebind.evil.example:8000",
                },
            ),
        ):
            pass


def test_all_state_mutating_api_routes_reject_missing_action_and_cross_origin(
    tmp_path: Path,
) -> None:
    """P1-1 regression: every non-GET /api/* route enforces header + Origin/Referer checks."""
    import re

    from fastapi.testclient import TestClient

    from app.config import Settings
    from app.main import create_app

    settings = Settings(MOCK_MODE=True, DATABASE_PATH=str(tmp_path / "all_mutations.db"))
    app = create_app(settings)
    schema = app.openapi()

    substitutions = {
        "pin_id": "1",
        "goal_id": "1",
        "build_id": "1",
        "artifact_id": "1",
        "timer_id": "1",
        "material_key": "cecilia",
        "layer_key": "waypoints",
        "map_key": "enkanomiya",
        "floor_id": "1",
        "node_id": "node-1",
        "category": "custom",
    }

    mutating_routes: list[tuple[str, str]] = []
    for raw_path, ops in schema["paths"].items():
        if not raw_path.startswith("/api/"):
            continue
        concrete_path = re.sub(
            r"\{([^}]+)\}",
            lambda m: substitutions.get(m.group(1), "1"),
            raw_path,
        )
        for method in ops:
            upper_method = method.upper()
            if upper_method in {"POST", "PUT", "PATCH", "DELETE"}:
                mutating_routes.append((upper_method, concrete_path))

    assert len(mutating_routes) >= 34

    with TestClient(app, base_url="http://127.0.0.1:8000") as client:
        for method, path in mutating_routes:
            action = (
                "updater"
                if path in {"/api/app/update-download", "/api/app/update-apply"}
                else "api"
            )
            r_no_hdr = client.request(
                method,
                path,
                headers={"Origin": "http://127.0.0.1:8000"},
            )
            assert r_no_hdr.status_code == 403, f"{method} {path} allowed missing action header"

            r_bad_origin = client.request(
                method,
                path,
                headers={
                    "Origin": "https://evil.example",
                    "X-Genshin-Companion-Action": action,
                },
            )
            assert r_bad_origin.status_code == 403, f"{method} {path} allowed evil Origin"

            r_bad_referer = client.request(
                method,
                path,
                headers={
                    "Referer": "https://evil.example/attack.html",
                    "X-Genshin-Companion-Action": action,
                },
            )
            assert r_bad_referer.status_code == 403, f"{method} {path} allowed evil Referer"


def test_frozen_mode_lockdown_and_ws_limits(tmp_path: Path, monkeypatch) -> None:
    """P1-2 regression: frozen mode locks origins to active port, hides docs, and caps WS."""
    from fastapi.testclient import TestClient
    from starlette.websockets import WebSocketDisconnect

    from app import paths as app_paths
    from app.config import Settings
    from app.main import create_app
    from app.routers.ws import MAX_WS_CLIENTS, MAX_WS_MESSAGE_BYTES

    monkeypatch.setattr(app_paths, "is_frozen", lambda: True)
    monkeypatch.setenv("GENSHIN_COMPANION_PORT", "8123")

    settings = Settings(MOCK_MODE=True, DATABASE_PATH=str(tmp_path / "frozen_lockdown.db"))
    assert settings.cors_origins_list == [
        "http://localhost:8123",
        "http://127.0.0.1:8123",
    ]

    app = create_app(settings)
    with TestClient(app, base_url="http://127.0.0.1:8123") as client:
        for doc_path in ("/docs", "/redoc", "/openapi.json"):
            assert client.get(doc_path).status_code == 404

        preflight = client.options(
            "/api/settings",
            headers={
                "Origin": "http://127.0.0.1:8123",
                "Access-Control-Request-Method": "PUT",
            },
        )
        assert preflight.headers.get("access-control-allow-credentials") != "true"

        dev_preflight = client.options(
            "/api/settings",
            headers={
                "Origin": "http://localhost:5173",
                "Access-Control-Request-Method": "PUT",
            },
        )
        assert dev_preflight.headers.get("access-control-allow-origin") != "http://localhost:5173"

        with (
            pytest.raises(WebSocketDisconnect),
            client.websocket_connect(
                "ws://127.0.0.1:8123/ws",
                headers={"Origin": "http://localhost:5173"},
            ),
        ):
            pass

        with client.websocket_connect(
            "ws://127.0.0.1:8123/ws",
            headers={"Origin": "http://127.0.0.1:8123"},
        ) as ws:
            first = ws.receive_json()
            assert first["type"] == "notes_update"
            ws.send_text("x" * (MAX_WS_MESSAGE_BYTES + 1))
            with pytest.raises(WebSocketDisconnect) as exc_info:
                ws.receive_text()
            assert exc_info.value.code == 1009

        # Enforce max concurrent WS clients
        open_sockets = []
        try:
            for _ in range(MAX_WS_CLIENTS):
                ctx = client.websocket_connect(
                    "ws://127.0.0.1:8123/ws",
                    headers={"Origin": "http://127.0.0.1:8123"},
                )
                ws_conn = ctx.__enter__()
                ws_conn.receive_json()
                open_sockets.append((ctx, ws_conn))
            with (
                pytest.raises(WebSocketDisconnect),
                client.websocket_connect(
                    "ws://127.0.0.1:8123/ws",
                    headers={"Origin": "http://127.0.0.1:8123"},
                ),
            ):
                pass
        finally:
            for ctx, _ws_conn in reversed(open_sockets):
                ctx.__exit__(None, None, None)


def test_installer_iss_stops_process_via_env_without_ps_interpolation(tmp_path: Path) -> None:
    """P0-2 regression: installer.iss must pass TargetExe via env var (safe with smart quotes)."""
    import os
    import re
    import subprocess
    import sys
    from pathlib import Path as _Path

    iss_path = _Path(__file__).resolve().parents[2] / "packaging" / "installer.iss"
    iss_text = iss_path.read_text(encoding="utf-8")

    assert "SetEnvironmentVariableW('GC_STOP_TARGET', TargetExe)" in iss_text
    assert "$env:GC_STOP_TARGET" in iss_text
    assert "EscapedTarget" not in iss_text

    if sys.platform != "win32":
        return

    match = re.search(
        r"PsScript\s*:=\s*(.*?);\s*if not SetEnvironmentVariableW",
        iss_text,
        re.DOTALL,
    )
    assert match is not None
    raw_pascal_expr = match.group(1)
    string_literals = re.findall(r"'((?:[^']|'')*)'", raw_pascal_expr)
    ps_script = "".join(lit.replace("''", "'") for lit in string_literals).replace(
        "{#AppExeName}", "GenshinCompanion.exe"
    )

    tricky_dir = tmp_path / "Oatie\u2019s '$; `App"
    tricky_dir.mkdir(parents=True, exist_ok=True)
    target_exe = tricky_dir / "GenshinCompanion.exe"
    target_exe.write_bytes(b"MZ-test")

    env = dict(os.environ)
    env["GC_STOP_TARGET"] = str(target_exe)
    res = subprocess.run(
        [
            "powershell.exe",
            "-NoProfile",
            "-NonInteractive",
            "-WindowStyle",
            "Hidden",
            "-ExecutionPolicy",
            "Bypass",
            "-Command",
            ps_script,
        ],
        env=env,
        capture_output=True,
        text=True,
        creationflags=subprocess.CREATE_NO_WINDOW,
        check=False,
    )
    assert res.returncode == 0, res.stderr
    assert res.stdout == ""
    assert res.stderr == ""


def test_release_workflow_pins_actions_and_splits_publish_permissions() -> None:
    """P1-4 regression: release-windows.yml must follow least-privilege + SHA pinning."""
    import re
    from pathlib import Path as _Path

    wf_path = (
        _Path(__file__).resolve().parents[2] / ".github" / "workflows" / "release-windows.yml"
    )
    wf_text = wf_path.read_text(encoding="utf-8")

    assert "build-windows:" in wf_text
    assert "publish-release:" in wf_text
    top_section = wf_text.split("jobs:", 1)[0]
    assert "contents: read" in top_section
    assert "contents: write" not in top_section

    uses_refs = re.findall(r"uses:\s*([^\s#]+)", wf_text)
    assert len(uses_refs) >= 6
    for ref in uses_refs:
        assert re.match(r"^[^@]+@[0-9a-f]{40}$", ref), f"Unpinned Action reference: {ref}"

    assert "--require-hashes -r packaging/requirements-lock.txt" in wf_text
    assert "actions/attest-build-provenance@" in wf_text


def test_dpapi_roundtrip_and_raw_cookie_log_scanner_uppercase() -> None:
    """P2-1 regression: DPAPI encrypts on Windows, handles corrupt input, and scanner flags env."""
    import sys

    from app.dpapi import DPAPI_PREFIX, protect_secret, unprotect_secret

    secret = "v2_dpapi_roundtrip_secret_987"
    protected = protect_secret(secret)
    if sys.platform == "win32":
        assert protected.startswith(DPAPI_PREFIX)
        assert secret not in protected
        assert unprotect_secret(protected) == secret
        assert unprotect_secret("dpapi:not-valid-base64!!!") is None
        assert unprotect_secret("dpapi:AAAA") is None
    assert unprotect_secret("legacy_plaintext") == "legacy_plaintext"

    unsafe_env_log = (
        "import logging\n"
        "logger = logging.getLogger(__name__)\n"
        "def f(HOYOLAB_LTOKEN_V2, HOYOLAB_LTMID_V2):\n"
        "    logger.info(HOYOLAB_LTOKEN_V2)\n"
        "    print(HOYOLAB_LTMID_V2)\n"
    )
    assert find_raw_cookie_log_violations(unsafe_env_log) == [
        (4, "HOYOLAB_LTOKEN_V2"),
        (5, "HOYOLAB_LTMID_V2"),
    ]


def test_security_headers_csp_and_external_theme_script(tmp_path: Path) -> None:
    """P2-3 regression: HTTP responses include CSP/XFO/nosniff/referrer and index.html is clean."""
    from fastapi.testclient import TestClient

    from app.config import Settings
    from app.main import create_app

    repo_root = Path(__file__).resolve().parents[2]
    index_html = (repo_root / "frontend" / "index.html").read_text(encoding="utf-8")
    assert '<script src="/theme-init.js"></script>' in index_html
    assert "localStorage.getItem" not in index_html
    assert (repo_root / "frontend" / "public" / "theme-init.js").is_file()

    settings = Settings(MOCK_MODE=True, DATABASE_PATH=str(tmp_path / "sec_headers.db"))
    app = create_app(settings)
    with TestClient(app, base_url="http://127.0.0.1:8000") as client:
        res = client.get("/api/health")
        assert res.status_code == 200
        assert res.headers.get("x-frame-options") == "DENY"
        assert res.headers.get("x-content-type-options") == "nosniff"
        assert res.headers.get("referrer-policy") == "no-referrer"
        csp = res.headers.get("content-security-policy", "")
        assert "frame-ancestors 'none'" in csp
        assert "script-src 'self'" in csp
        assert "script-src 'self' 'unsafe-inline'" not in csp
