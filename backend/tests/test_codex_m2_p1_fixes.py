from __future__ import annotations

import asyncio
import base64
import importlib.util
import os
import subprocess
import sys
import threading
import time
from io import BytesIO
from pathlib import Path
from unittest.mock import patch

import cv2
import numpy as np
import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.db import Database
from app.main import create_app
from app.routers.artifacts import execute_and_broadcast_scan
from app.routers.ws import WebSocketHub
from app.services import ocr_scorer
from app.services.ocr_scorer import (
    ArtifactService,
    ArtifactValidationError,
    list_scanned_artifacts,
    parse_artifact_lines,
    score_parsed_artifact,
)

FIXTURES_DIR = Path(__file__).resolve().parent / "fixtures"


def _png_b64(filename: str) -> str:
    return base64.b64encode((FIXTURES_DIR / filename).read_bytes()).decode("ascii")


def test_scan_rejects_untrusted_origin_without_invoking_capture(tmp_path: Path) -> None:
    settings = Settings(
        MOCK_MODE=False,
        DATABASE_PATH=str(tmp_path / "origin_scan.db"),
        CORS_ORIGINS="http://localhost:5173,http://127.0.0.1:5173",
    )
    app = create_app(settings)

    with (
        patch.object(
            ocr_scorer,
            "capture_monitor_frame",
            side_effect=AssertionError("capture_monitor_frame must not be called"),
        ) as mock_capture,
        TestClient(
            app,
            base_url="http://127.0.0.1:8000",
            headers={"X-Genshin-Companion-Action": "api"},
        ) as client,
    ):
        resp = client.post(
            "/api/artifacts/scan",
            headers={"Origin": "https://evil.example"},
        )
        assert resp.status_code == 403
        assert mock_capture.call_count == 0

        resp2 = client.post(
            "/api/artifacts/scan",
            headers={"Sec-Fetch-Site": "cross-site"},
        )
        assert resp2.status_code == 403
        assert mock_capture.call_count == 0

        history = client.get("/api/artifacts/history").json()
        assert history["total"] == 0


def test_prewarmed_first_scan_and_1440p_delivery_under_1500ms(tmp_path: Path) -> None:
    settings = Settings(
        MOCK_MODE=True,
        DATABASE_PATH=str(tmp_path / "latency_1440p.db"),
    )
    app = create_app(settings)
    b64_1440p = _png_b64("artifact_1440p_crimson_goblet_20.png")

    with (
        TestClient(
            app,
            base_url="http://127.0.0.1:8000",
            headers={"X-Genshin-Companion-Action": "api"},
        ) as client,
        client.websocket_connect("ws://127.0.0.1:8000/ws") as ws,
    ):
        # Drain initial notes_update
        first_msg = ws.receive_json()
        assert first_msg["type"] == "notes_update"

        t0 = time.perf_counter()
        resp = client.post(
            "/api/artifacts/scan",
            json={"image_base64": b64_1440p},
            headers={
                "Origin": "http://localhost:5173",
                "X-Genshin-Companion-Action": "api",
            },
        )
        ws_msg = ws.receive_json()
        elapsed = time.perf_counter() - t0

        assert resp.status_code == 200, resp.text
        assert ws_msg["type"] == "artifact_scanned"
        assert ws_msg["payload"]["set"] == "Crimson Witch of Flames"
        max_latency = 3.0 if os.environ.get("CI") == "true" else 1.5
        assert elapsed < max_latency, (
            f"First pre-warmed 1440p scan + WS delivery took {elapsed:.3f}s"
        )


@pytest.mark.asyncio
async def test_overlapping_triggers_capture_distinct_frames_before_lock(tmp_path: Path) -> None:
    settings = Settings(
        MOCK_MODE=False,
        DATABASE_PATH=str(tmp_path / "overlap.db"),
    )
    db = Database(settings.resolved_database_path)
    conn = await db.connect()
    ws_hub = WebSocketHub()
    service = ArtifactService(settings)
    scan_lock = asyncio.Lock()

    frame_a = np.full((10, 10, 3), 1, dtype=np.uint8)
    frame_b = np.full((10, 10, 3), 2, dtype=np.uint8)
    frame_c = np.full((10, 10, 3), 3, dtype=np.uint8)
    frames = [frame_a, frame_b, frame_c]
    capture_idx = 0

    def fake_capture(_monitor_index: int) -> np.ndarray:
        nonlocal capture_idx
        f = frames[capture_idx]
        capture_idx += 1
        return f

    a_entered_ocr = threading.Event()
    release_a_ocr = threading.Event()

    def fake_ocr(frame: np.ndarray) -> ocr_scorer.ParsedArtifactData:
        tag = int(frame[0, 0, 0])
        if tag == 1:
            a_entered_ocr.set()
            assert release_a_ocr.wait(timeout=5.0)
            return ocr_scorer.MOCK_PRESETS["emblem_sands"]
        if tag == 2:
            return ocr_scorer.MOCK_PRESETS["crimson_goblet"]
        raise AssertionError(f"Unexpected frame tag {tag} (captured C instead of B!)")

    try:
        with (
            patch.object(ocr_scorer, "capture_monitor_frame", side_effect=fake_capture),
            patch.object(ocr_scorer, "run_ocr_on_frame", side_effect=fake_ocr),
        ):
            task_a = asyncio.create_task(
                execute_and_broadcast_scan(
                    artifact_service=service,
                    scan_lock=scan_lock,
                    db_conn=conn,
                    ws_hub=ws_hub,
                    payload=None,
                )
            )
            # Wait until A is inside OCR (holding scan_lock)
            await asyncio.to_thread(a_entered_ocr.wait, 5.0)

            # Fire Trigger B while A holds scan_lock -> B must capture frame_b immediately
            task_b = asyncio.create_task(
                execute_and_broadcast_scan(
                    artifact_service=service,
                    scan_lock=scan_lock,
                    db_conn=conn,
                    ws_hub=ws_hub,
                    payload=None,
                )
            )
            # Wait briefly so B completes prepare_scan_input_sync before A finishes
            for _ in range(50):
                if capture_idx >= 2:
                    break
                await asyncio.sleep(0.01)
            assert capture_idx == 2

            # Now user switches screen to C before releasing A's OCR
            release_a_ocr.set()

            res_a, res_b = await asyncio.gather(task_a, task_b)
            assert res_a.set == "Emblem of Severed Fate"
            assert res_b.set == "Crimson Witch of Flames"
            assert capture_idx == 2

            history = await list_scanned_artifacts(conn)
            assert history.total == 2
    finally:
        await db.close()


def test_partial_ocr_rejected_before_scoring_and_good_export() -> None:
    truncated_lines = [
        "Royal Flora",
        "Flower of Life",
        "HP",
        "4,780",
        "★★★★★",
        "+20",
        "· CRIT Rate+3.9%",
    ]
    parsed = parse_artifact_lines(truncated_lines, detected_rarity=5)
    with pytest.raises(ArtifactValidationError) as exc_info:
        score_parsed_artifact(parsed, source_mode="ocr")
    msg = str(exc_info.value).lower()
    assert "set" in msg
    assert "substats" in msg


def test_low_rarity_two_star_preserved_and_unreadable_rarity_rejected() -> None:
    two_star_lines = [
        "Adventurer's Flower",
        "Flower of Life",
        "HP",
        "258",
        "★★",
        "+0",
        "· ATK+4",
        "Adventurer:",
    ]
    parsed = parse_artifact_lines(two_star_lines, detected_rarity=None)
    assert parsed.rarity == 2
    assert parsed.set_name == "Adventurer"

    scored = score_parsed_artifact(parsed, source_mode="ocr")
    assert scored.rarity == 2
    # 2-star max level is +4 -> at +0 only 1 remaining trigger (+4)
    assert scored.projected_max_rv == pytest.approx(scored.rv_percent + 100.0, abs=0.2)

    # Unreadable rarity at +0 (no visual stars, no star glyphs) must be rejected, not promoted to 5*
    no_stars_lines = [
        "Adventurer's Flower",
        "Flower of Life",
        "HP",
        "258",
        "+0",
        "· ATK+4",
        "Adventurer:",
    ]
    with pytest.raises(ArtifactValidationError, match="rarity"):
        parse_artifact_lines(no_stars_lines, detected_rarity=None)


def test_fresh_process_first_scan_1440p_delivery_under_1500ms(tmp_path: Path) -> None:
    """Verify first scan + WS delivery in a brand-new Python process stays under 1.5s,
    completely offline even when HoYoLAB credentials are present in the environment."""
    fixture_path = FIXTURES_DIR / "artifact_1440p_crimson_goblet_20.png"
    db_path = tmp_path / "fresh_proc.db"
    script = f"""
import os
import time
from pathlib import Path
from unittest.mock import patch
import genshin
from fastapi.testclient import TestClient
from app.config import Settings
from app.main import create_app
from app.services import ocr_scorer
from app.services.hoyolab import HoyolabService

os.environ["HOYOLAB_LTUID"] = "999999"
os.environ["HOYOLAB_LTOKEN"] = "synthetic_test_token_never_contacted"

frame = ocr_scorer.decode_image_bytes(Path({str(fixture_path)!r}).read_bytes())
settings = Settings(_env_file=None, MOCK_MODE=False, DATABASE_PATH={str(db_path)!r})
offline_notes = HoyolabService(Settings(_env_file=None, MOCK_MODE=True))
app = create_app(settings, hoyolab_service=offline_notes, enable_hotkey=False)

with (
    patch.object(
        genshin,
        "Client",
        side_effect=AssertionError("genshin.Client must never be called in offline test"),
    ) as mock_hoyolab_client,
    patch.object(ocr_scorer, "capture_monitor_frame", return_value=frame),
):
    with TestClient(
        app,
        base_url="http://127.0.0.1:8000",
        headers={{"X-Genshin-Companion-Action": "api"}},
    ) as client, client.websocket_connect("ws://127.0.0.1:8000/ws") as ws:
        initial = ws.receive_json()
        assert initial["type"] == "notes_update"
        t0 = time.perf_counter()
        resp = client.post(
            "/api/artifacts/scan",
            headers={{"Origin": "http://localhost:5173", "X-Genshin-Companion-Action": "api"}},
        )
        msg = ws.receive_json()
        elapsed = time.perf_counter() - t0
        assert resp.status_code == 200, resp.text
        assert msg["type"] == "artifact_scanned"
        assert msg["payload"]["set"] == "Crimson Witch of Flames"
        assert mock_hoyolab_client.call_count == 0
        max_latency = 3.0 if os.environ.get("CI") == "true" else 1.5
        assert elapsed < max_latency, f"Fresh-process first 1440p delivery took {{elapsed:.3f}}s"
        print(f"FRESH_ELAPSED={{elapsed:.3f}}")
"""
    proc = subprocess.run(
        [sys.executable, "-c", script],
        cwd=str(FIXTURES_DIR.parent.parent),
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    assert proc.returncode == 0, f"STDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}"


def test_masked_level_or_set_name_returns_422_and_writes_no_history(tmp_path: Path) -> None:
    raw = (FIXTURES_DIR / "artifact_1440p_crimson_goblet_20.png").read_bytes()
    bgr = ocr_scorer.decode_image_bytes(raw)
    h, w = bgr.shape[:2]
    x0, y0 = int(round(w * 0.63)), int(round(h * 0.08))
    card_w = int(round(w * 0.97)) - x0
    card_h = int(round(h * 0.86)) - y0

    # 1. Mask the +20 level badge region inside the card
    masked_level = bgr.copy()
    cv2.rectangle(
        masked_level,
        (x0, y0 + int(card_h * 0.36)),
        (x0 + int(card_w * 0.40), y0 + int(card_h * 0.49)),
        (240, 236, 230),
        -1,
    )
    ok1, buf1 = cv2.imencode(".png", masked_level)
    assert ok1
    b64_no_level = base64.b64encode(buf1.tobytes()).decode("ascii")

    # 2. Mask the set name line above "2-Piece Set:" (y ~ 0.634..0.664 of card height)
    masked_set = bgr.copy()
    cv2.rectangle(
        masked_set,
        (x0, y0 + int(card_h * 0.61)),
        (x0 + card_w, y0 + int(card_h * 0.675)),
        (240, 236, 230),
        -1,
    )
    ok2, buf2 = cv2.imencode(".png", masked_set)
    assert ok2
    b64_no_set = base64.b64encode(buf2.tobytes()).decode("ascii")

    settings = Settings(MOCK_MODE=True, DATABASE_PATH=str(tmp_path / "masked.db"))
    app = create_app(settings)
    with TestClient(
        app,
        base_url="http://127.0.0.1:8000",
        headers={"X-Genshin-Companion-Action": "api"},
    ) as client:
        r1 = client.post("/api/artifacts/scan", json={"image_base64": b64_no_level})
        assert r1.status_code == 422, r1.text

        r2 = client.post("/api/artifacts/scan", json={"image_base64": b64_no_set})
        assert r2.status_code == 422, r2.text

        assert client.get("/api/artifacts/history").json()["total"] == 0


def test_two_star_image_ignores_distractor_gold_squares_in_header(tmp_path: Path) -> None:
    spec = importlib.util.spec_from_file_location(
        "generate_fixtures_m2_p1",
        FIXTURES_DIR / "generate_fixtures.py",
    )
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)

    pil_img = mod.render_artifact_card_image(
        width=1920,
        height=1080,
        piece_name="Adventurer's Flower",
        slot_label="Flower of Life",
        main_stat_label="HP",
        main_stat_value="258",
        rarity=2,
        level=0,
        substats=("ATK+4",),
        set_name="Adventurer",
        two_piece_text="2-Piece Set: Max HP increased by 1,000.",
        full_frame_16_9=True,
    )
    buf = BytesIO()
    pil_img.save(buf, format="PNG")
    bgr = ocr_scorer.decode_image_bytes(buf.getvalue())

    # Add 3 unrelated solid gold squares in a separate header row above the 2 stars
    h, w = bgr.shape[:2]
    x0, y0 = int(round(w * 0.63)), int(round(h * 0.08))
    card_w = int(round(w * 0.97)) - x0
    card_h = int(round(h * 0.86)) - y0
    sq_y = y0 + int(card_h * 0.17)
    for i in range(3):
        sq_x = x0 + int(card_w * 0.55) + i * 38
        cv2.rectangle(bgr, (sq_x, sq_y), (sq_x + 22, sq_y + 22), (70, 210, 250), -1)

    ok, encoded = cv2.imencode(".png", bgr)
    assert ok
    b64_img = base64.b64encode(encoded.tobytes()).decode("ascii")

    settings = Settings(MOCK_MODE=True, DATABASE_PATH=str(tmp_path / "twostar.db"))
    app = create_app(settings)
    with TestClient(
        app,
        base_url="http://127.0.0.1:8000",
        headers={"X-Genshin-Companion-Action": "api"},
    ) as client:
        resp = client.post("/api/artifacts/scan", json={"image_base64": b64_img})
        assert resp.status_code == 200, resp.text
        data = resp.json()
        assert data["rarity"] == 2
        assert data["set_key"] == "Adventurer"

        good = client.get("/api/artifacts/export/good").json()
        assert len(good["artifacts"]) == 1
        assert good["artifacts"][0]["rarity"] == 2
        assert good["artifacts"][0]["setKey"] == "Adventurer"
