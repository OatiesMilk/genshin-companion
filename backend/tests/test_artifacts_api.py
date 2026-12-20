from __future__ import annotations

import ast
import base64
from io import BytesIO
from pathlib import Path

import numpy as np
import pytest
from fastapi.testclient import TestClient
from PIL import Image

from app.config import Settings
from app.main import create_app
from app.services import ocr_scorer

FIXTURES_DIR = Path(__file__).resolve().parent / "fixtures"
BACKEND_APP_DIR = Path(__file__).resolve().parent.parent / "app"


def _png_b64(path: Path) -> str:
    return base64.b64encode(path.read_bytes()).decode("ascii")


def _pil_to_b64(img: Image.Image) -> str:
    buf = BytesIO()
    img.save(buf, format="PNG")
    return base64.b64encode(buf.getvalue()).decode("ascii")


def test_health_remains_m1_compatible(client: TestClient) -> None:
    res = client.get("/api/health")
    assert res.status_code == 200
    assert res.json() == {
        "status": "ok",
        "mock_mode": True,
        "active_modules": ["notes", "planner", "timers"],
    }


def test_mock_scan_history_pagination_delete_and_persistence(
    tmp_path: Path,
) -> None:
    db_path = str(tmp_path / "artifacts_persist.db")
    settings = Settings(MOCK_MODE=True, DATABASE_PATH=db_path)

    app1 = create_app(settings)
    with TestClient(
        app1,
        base_url="http://127.0.0.1:8000",
        headers={"X-Genshin-Companion-Action": "api"},
    ) as tc1:
        # Empty body POST succeeds in MOCK_MODE
        r1 = tc1.post("/api/artifacts/scan")
        assert r1.status_code == 200, r1.text
        d1 = r1.json()
        assert d1["source_mode"] == "mock"
        assert d1["rarity"] == 5
        assert 0 <= d1["level"] <= 20
        assert len(d1["top_characters"]) >= 1

        # JSON {} POST also succeeds and cycles mock presets
        r2 = tc1.post("/api/artifacts/scan", json={})
        assert r2.status_code == 200, r2.text
        d2 = r2.json()
        assert d2["id"] != d1["id"]

        r3 = tc1.post("/api/artifacts/scan", json={})
        assert r3.status_code == 200, r3.text
        d3 = r3.json()

        # History pagination: ordered newest first (d3, d2, d1)
        page1 = tc1.get("/api/artifacts/history?limit=2&offset=0")
        assert page1.status_code == 200
        p1 = page1.json()
        assert p1["total"] == 3
        assert p1["limit"] == 2
        assert p1["offset"] == 0
        assert [item["id"] for item in p1["items"]] == [d3["id"], d2["id"]]

        page2 = tc1.get("/api/artifacts/history?limit=2&offset=2")
        assert page2.status_code == 200
        p2 = page2.json()
        assert p2["total"] == 3
        assert [item["id"] for item in p2["items"]] == [d1["id"]]

        # Delete single entry + 404 on repeat
        del_one = tc1.delete(f"/api/artifacts/history/{d2['id']}")
        assert del_one.status_code == 204
        assert tc1.delete(f"/api/artifacts/history/{d2['id']}").status_code == 404

    # Recreate app against same SQLite DB -> remaining 2 items persist
    app2 = create_app(settings)
    with TestClient(
        app2,
        base_url="http://127.0.0.1:8000",
        headers={"X-Genshin-Companion-Action": "api"},
    ) as tc2:
        hist = tc2.get("/api/artifacts/history")
        assert hist.status_code == 200
        h_json = hist.json()
        assert h_json["total"] == 2
        assert [item["id"] for item in h_json["items"]] == [d3["id"], d1["id"]]

        # Clear all history
        clr = tc2.delete("/api/artifacts/history", headers={"Origin": "http://127.0.0.1:5173"})
        assert clr.status_code == 204
        assert clr.content == b""
        assert clr.headers["X-Artifact-Cleared-Through"] == str(d3["id"])
        assert "X-Artifact-Cleared-Through" in clr.headers["access-control-expose-headers"]
        after_clr = tc2.get("/api/artifacts/history").json()
        assert after_clr["total"] == 0
        assert after_clr["items"] == []
        empty = tc2.delete("/api/artifacts/history")
        assert empty.headers["X-Artifact-Cleared-Through"] == "0"
        assert tc2.post("/api/artifacts/scan").json()["id"] > d3["id"]


def test_clear_immediately_after_scan_commit(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    conn = client.app.state.db.connection
    commit = conn.commit
    deleted = []

    async def commit_then_clear() -> None:
        await commit()
        monkeypatch.setattr(conn, "commit", commit)
        deleted.append(await ocr_scorer.clear_scanned_artifacts(conn))

    monkeypatch.setattr(conn, "commit", commit_then_clear)
    scan = client.post("/api/artifacts/scan")
    assert scan.status_code == 200
    assert deleted == [scan.json()["id"]]
    assert client.get("/api/artifacts/history").json()["total"] == 0


def test_scan_precedence_and_validation_errors(tmp_path: Path) -> None:
    emblem_path = FIXTURES_DIR / "artifact_1080p_emblem_sands_20.png"
    crimson_path = FIXTURES_DIR / "artifact_1440p_crimson_goblet_20.png"

    settings = Settings(
        MOCK_MODE=True,
        DATABASE_PATH=str(tmp_path / "precedence.db"),
        ARTIFACTS_MOCK_FIXTURE=str(emblem_path),
    )
    app = create_app(settings)

    with TestClient(
        app,
        base_url="http://127.0.0.1:8000",
        headers={"X-Genshin-Companion-Action": "api"},
    ) as tc:
        # 1. ARTIFACTS_MOCK_FIXTURE runs real OCR/CV when no image_base64 or fixture_name
        fix_res = tc.post("/api/artifacts/scan")
        assert fix_res.status_code == 200, fix_res.text
        fix_data = fix_res.json()
        assert fix_data["source_mode"] == "fixture"
        assert fix_data["set_key"] == "EmblemOfSeveredFate"

        # 2. Unknown or invalid fixture_name returns 422
        assert (
            tc.post(
                "/api/artifacts/scan",
                json={"fixture_name": "nonexistent_fixture_xyz"},
            ).status_code
            == 422
        )
        assert (
            tc.post(
                "/api/artifacts/scan",
                json={"fixture_name": "../etc/passwd"},
            ).status_code
            == 422
        )

        # 3. image_base64 (with data URI prefix) takes precedence over fixture_name & env fixture
        crimson_b64 = _png_b64(crimson_path)
        b64_res = tc.post(
            "/api/artifacts/scan",
            json={
                "image_base64": f"data:image/png;base64,{crimson_b64}",
                "fixture_name": "nonexistent_fixture_xyz",
            },
        )
        assert b64_res.status_code == 200, b64_res.text
        b64_data = b64_res.json()
        assert b64_data["source_mode"] == "fixture"
        assert b64_data["set_key"] == "CrimsonWitchOfFlames"
        assert b64_data["main_stat_key"] == "pyro_dmg_"

        # 4. Corrupt image_base64 -> 422
        assert (
            tc.post(
                "/api/artifacts/scan",
                json={"image_base64": "not-valid-base64!!!"},
            ).status_code
            == 422
        )
        assert (
            tc.post(
                "/api/artifacts/scan",
                json={"image_base64": base64.b64encode(b"not-a-png").decode("ascii")},
            ).status_code
            == 422
        )

        # 5. Oversized payload (> 12 MB) -> 422
        oversized_raw = b"A" * (12 * 1024 * 1024 + 128)
        oversized_b64 = base64.b64encode(oversized_raw).decode("ascii")
        assert (
            tc.post(
                "/api/artifacts/scan",
                json={"image_base64": oversized_b64},
            ).status_code
            == 422
        )

        # 6. Oversized image dimensions (> 8192x8192) -> 422
        prev_max = Image.MAX_IMAGE_PIXELS
        Image.MAX_IMAGE_PIXELS = None
        try:
            huge_img = Image.new("RGB", (8250, 8250), (20, 26, 38))
            huge_b64 = _pil_to_b64(huge_img)
        finally:
            Image.MAX_IMAGE_PIXELS = prev_max
        assert (
            tc.post(
                "/api/artifacts/scan",
                json={"image_base64": huge_b64},
            ).status_code
            == 422
        )

        # 7. Unreadable blank card image -> 422
        blank_img = Image.new("RGB", (650, 840), (20, 26, 38))
        assert (
            tc.post(
                "/api/artifacts/scan",
                json={"image_base64": _pil_to_b64(blank_img)},
            ).status_code
            == 422
        )


def test_missing_artifacts_mock_fixture_fails_explicitly_with_422(
    tmp_path: Path,
) -> None:
    settings = Settings(
        MOCK_MODE=True,
        DATABASE_PATH=str(tmp_path / "missing_fixture.db"),
        ARTIFACTS_MOCK_FIXTURE=str(tmp_path / "does_not_exist.png"),
    )
    app = create_app(settings)
    with TestClient(
        app,
        base_url="http://127.0.0.1:8000",
        headers={"X-Genshin-Companion-Action": "api"},
    ) as tc:
        res = tc.post("/api/artifacts/scan")
        assert res.status_code == 422


def test_live_mode_mss_capture_uses_ocr_source_mode(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    emblem_path = FIXTURES_DIR / "artifact_1080p_emblem_sands_20.png"
    rgb = np.array(Image.open(emblem_path).convert("RGB"))
    h, w, _ = rgb.shape
    bgra = np.empty((h, w, 4), dtype=np.uint8)
    bgra[:, :, 0] = rgb[:, :, 2]
    bgra[:, :, 1] = rgb[:, :, 1]
    bgra[:, :, 2] = rgb[:, :, 0]
    bgra[:, :, 3] = 255

    class _FakeShot:
        def __init__(self, arr: np.ndarray) -> None:
            self._arr = arr
            self.width = arr.shape[1]
            self.height = arr.shape[0]
            self.size = (self.width, self.height)
            self.bgra = arr.tobytes()
            self.rgb = rgb.tobytes()

        def __array__(self, dtype=None):
            return self._arr if dtype is None else self._arr.astype(dtype)

    class _FakeMSS:
        def __init__(self) -> None:
            self.monitors = [
                {"left": 0, "top": 0, "width": w, "height": h},
                {"left": 0, "top": 0, "width": w, "height": h},
            ]

        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc, tb):
            return False

        def grab(self, monitor: dict) -> _FakeShot:
            return _FakeShot(bgra)

    import mss

    monkeypatch.setattr(mss, "mss", _FakeMSS)
    if hasattr(ocr_scorer, "mss"):
        attr = ocr_scorer.mss
        if callable(attr):
            monkeypatch.setattr(ocr_scorer, "mss", _FakeMSS)
        elif hasattr(attr, "mss"):
            monkeypatch.setattr(attr, "mss", _FakeMSS)

    settings = Settings(
        MOCK_MODE=False,
        MONITOR_INDEX=1,
        DATABASE_PATH=str(tmp_path / "live_mss.db"),
    )
    app = create_app(settings)
    with TestClient(
        app,
        base_url="http://127.0.0.1:8000",
        headers={"X-Genshin-Companion-Action": "api"},
    ) as tc:
        res = tc.post("/api/artifacts/scan")
        assert res.status_code == 200, res.text
        data = res.json()
        assert data["source_mode"] == "ocr"
        assert data["set_key"] == "EmblemOfSeveredFate"
        assert data["slot"] == "sands"
        assert data["main_stat_key"] == "enerRech_"


def test_good_v2_export_and_config_endpoint(tmp_path: Path) -> None:
    emblem_path = FIXTURES_DIR / "artifact_1080p_emblem_sands_20.png"
    settings = Settings(
        MOCK_MODE=True,
        DATABASE_PATH=str(tmp_path / "good_export.db"),
        ARTIFACT_HOTKEY="  ctrl+f8 ",
        ENABLE_HOTKEY=False,
        MONITOR_INDEX=2,
    )
    app = create_app(settings)
    with TestClient(
        app,
        base_url="http://127.0.0.1:8000",
        headers={"X-Genshin-Companion-Action": "api"},
    ) as tc:
        cfg = tc.get("/api/artifacts/config")
        assert cfg.status_code == 200
        assert cfg.json() == {
            "hotkey": "CTRL+F8",
            "hotkey_enabled": False,
            "monitor_index": 2,
        }

        scan_res = tc.post(
            "/api/artifacts/scan",
            json={"image_base64": _png_b64(emblem_path)},
        )
        assert scan_res.status_code == 200

        export_res = tc.get("/api/artifacts/export/good")
        assert export_res.status_code == 200
        good = export_res.json()
        assert good["format"] == "GOOD"
        assert good["version"] == 2
        assert good["source"] == "Genshin Companion"
        assert len(good["artifacts"]) == 1

        art = good["artifacts"][0]
        assert set(art.keys()) == {
            "setKey",
            "slotKey",
            "level",
            "rarity",
            "mainStatKey",
            "location",
            "lock",
            "substats",
        }
        assert art["setKey"] == "EmblemOfSeveredFate"
        assert art["slotKey"] == "sands"
        assert art["level"] == 20
        assert art["rarity"] == 5
        assert art["mainStatKey"] == "enerRech_"
        assert art["location"] == ""
        assert art["lock"] is False
        assert len(art["substats"]) == 4
        for sub in art["substats"]:
            assert set(sub.keys()) == {"key", "value"}

        dl_res = tc.get("/api/artifacts/export/good?download=true")
        assert dl_res.status_code == 200
        disp = dl_res.headers.get("content-disposition", "")
        assert "attachment" in disp
        assert "genshin-companion-artifacts.good.json" in disp


def test_websocket_broadcasts_artifact_scanned_and_artifact_error(
    tmp_path: Path,
) -> None:
    settings = Settings(
        MOCK_MODE=True,
        DATABASE_PATH=str(tmp_path / "ws_artifacts.db"),
    )
    app = create_app(settings, ws_interval_seconds=60.0)

    with TestClient(
        app,
        base_url="http://127.0.0.1:8000",
        headers={"X-Genshin-Companion-Action": "api"},
    ) as tc, tc.websocket_connect("ws://127.0.0.1:8000/ws") as ws:
        initial = ws.receive_json()
        assert initial["type"] == "notes_update"

        scan_res = tc.post("/api/artifacts/scan")
        assert scan_res.status_code == 200
        scanned = scan_res.json()

        ws_msg = ws.receive_json()
        assert ws_msg["type"] == "artifact_scanned"
        assert ws_msg["payload"]["id"] == scanned["id"]
        assert ws_msg["payload"]["set_key"] == scanned["set_key"]
        assert ws_msg["payload"]["cv"] == scanned["cv"]

        # Verify scoped artifact_error broadcast on the app's active portal loop
        assert tc.portal is not None
        tc.portal.call(
            app.state.ws_hub.broadcast_artifact_error,
            "No artifact card detected",
        )
        err_msg = ws.receive_json()
        assert err_msg == {
            "type": "artifact_error",
            "payload": {"detail": "No artifact card detected"},
        }


def test_static_safety_no_input_simulation_or_process_hooks() -> None:
    forbidden_identifiers = {
        "SendInput",
        "keybd_event",
        "mouse_event",
        "WH_KEYBOARD_LL",
        "SetWindowsHookEx",
        "SetWindowsHookExW",
        "SetWindowsHookExA",
        "pynput",
        "pyautogui",
        "pydirectinput",
        "ReadProcessMemory",
        "OpenProcess",
    }

    violations: list[str] = []
    for py_file in sorted(BACKEND_APP_DIR.rglob("*.py")):
        source = py_file.read_text(encoding="utf-8")
        tree = ast.parse(source, filename=str(py_file))

        # Collect docstring node ids to ignore explanatory safety comments/docstrings
        docstring_ids: set[int] = set()
        for node in ast.walk(tree):
            if (
                isinstance(
                    node,
                    (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef),
                )
                and node.body
                and isinstance(node.body[0], ast.Expr)
                and isinstance(node.body[0].value, ast.Constant)
                and isinstance(node.body[0].value.value, str)
            ):
                docstring_ids.add(id(node.body[0].value))

        for node in ast.walk(tree):
            if isinstance(node, ast.Name) and node.id in forbidden_identifiers:
                violations.append(f"{py_file}: Name {node.id}")
            elif isinstance(node, ast.Attribute) and node.attr in forbidden_identifiers:
                violations.append(f"{py_file}: Attribute {node.attr}")
            elif (
                isinstance(node, ast.Import)
                and any(alias.name.split(".")[0] in forbidden_identifiers for alias in node.names)
            ):
                violations.append(f"{py_file}: Import {node.names}")
            elif (
                isinstance(node, ast.ImportFrom)
                and node.module
                and node.module.split(".")[0] in forbidden_identifiers
            ):
                violations.append(f"{py_file}: ImportFrom {node.module}")
            elif (
                isinstance(node, ast.Constant)
                and isinstance(node.value, str)
                and id(node) not in docstring_ids
                and any(tok in node.value for tok in forbidden_identifiers)
            ):
                violations.append(f"{py_file}: String literal {node.value!r}")

    assert violations == []
